"""Sensor #28 — US Census Building Permits Survey (BPS) County Flat-File Collector.

Keyless flat-file source (avoids the May 2026 api.census.gov API key mandate):
    Base directory: https://www2.census.gov/econ/bps/County/
    - Current month: co<YYMM>c.txt   (e.g., co2609c.txt)
    - Year-to-date:  co<YYMM>y.txt   (e.g., co2609y.txt — includes late reports/revisions)
    - Annual:        co<YYYY>a.txt   (4-digit year, e.g., co2025a.txt)

File format verified against Census cntyasc.pdf + 2026 live parsers:
- 2 header rows + 1 blank line before data rows.
- 30 comma-separated columns:
    1: Survey Date, 2: FIPS State (02-padded, TX='48'), 3: FIPS County (03-padded, Starr='427'),
    4: Region, 5: Division, 6: County Name,
    7-18: Estimates With Imputation (1u, 2u, 3-4u, 5+u -> Bldgs, Units, Value),
    19-30: Reported Only (1u, 2u, 3-4u, 5+u -> Bldgs, Units, Value).

Null rule (standing Pineapple rule: unknown numbers are BLANK, never 0):
suppressed/missing component values (e.g. 'D') parse as None and stay None;
a total is None (blank) when ANY component is unknown; the sum of the known
components is kept separately in totals_estimated.known_partial_sums, and
totals_estimated.partial flags any partially-known total.

Default filter: Starr County (48427) + RGV peer counties (Hidalgo 48215, Cameron 48061, Willacy 48489).
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

BPS_BASE_URL = "https://www2.census.gov/econ/bps/County/"
USER_AGENT = "PineappleIntelligence/1.0 (read-only public-data collector; contact: owner-local)"

# Starr County (48427) + RGV peers
DEFAULT_TARGET_FIPS = ("48427", "48215", "48061", "48489")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_bps_url(*, year: int, month: Optional[int] = None, mode: str = "current") -> str:
    """Build official Census BPS County flat-file URL.

    mode:
      - 'current' -> coYYMMc.txt
      - 'ytd'     -> coYYMMy.txt
      - 'annual'  -> coYYYYa.txt (4-digit year)
    """
    m = mode.lower().strip()
    if m == "annual":
        return f"{BPS_BASE_URL}co{int(year):04d}a.txt"
    if month is None or not (1 <= int(month) <= 12):
        raise ValueError("month (1-12) is required for current or ytd mode")
    yy = int(year) % 100
    suffix = "c" if m == "current" else ("y" if m == "ytd" else None)
    if suffix is None:
        raise ValueError(f"Unsupported mode: {mode!r} (expected current, ytd, or annual)")
    return f"{BPS_BASE_URL}co{yy:02d}{int(month):02d}{suffix}.txt"


def _to_int(val: str) -> Optional[int]:
    s = val.strip().replace(",", "")
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def parse_bps_county_text(
    text: str,
    *,
    target_fips: Optional[Sequence[str]] = DEFAULT_TARGET_FIPS,
) -> List[Dict[str, Any]]:
    """Parse Census BPS county ASCII comma-delimited text into structured records."""
    target_set = {f.strip().zfill(5) for f in target_fips} if target_fips else None
    records: List[Dict[str, Any]] = []

    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if len(row) < 18:
            continue
        survey_date = row[0].strip()
        # Skip header lines cleanly (data rows always start with 4- or 6-digit numeric survey date)
        if not survey_date.isdigit():
            continue

        state_fips = row[1].strip().zfill(2)
        county_fips = row[2].strip().zfill(3)
        full_fips = f"{state_fips}{county_fips}"
        if target_set is not None and full_fips not in target_set:
            continue

        def _triplet(start_idx: int) -> Dict[str, Optional[int]]:
            if len(row) <= start_idx + 2:
                return {"buildings": None, "units": None, "valuation_raw": None}
            return {
                "buildings": _to_int(row[start_idx]),
                "units": _to_int(row[start_idx + 1]),
                "valuation_raw": _to_int(row[start_idx + 2]),
            }

        est = {
            "unit_1": _triplet(6),
            "unit_2": _triplet(9),
            "unit_3_4": _triplet(12),
            "unit_5_plus": _triplet(15),
        }
        rep = {
            "unit_1": _triplet(18),
            "unit_2": _triplet(21),
            "unit_3_4": _triplet(24),
            "unit_5_plus": _triplet(27),
        }

        total_est_units = _sum_total([v["units"] for v in est.values()])
        total_est_bldgs = _sum_total([v["buildings"] for v in est.values()])
        total_est_val = _sum_total([v["valuation_raw"] for v in est.values()])
        partial_est_units = _sum_known([v["units"] for v in est.values()])
        partial_est_bldgs = _sum_known([v["buildings"] for v in est.values()])
        partial_est_val = _sum_known([v["valuation_raw"] for v in est.values()])
        unknown_components = sorted(
            key for key, v in est.items() if any(x is None for x in v.values())
        )

        records.append({
            "survey_date": survey_date,
            "state_fips": state_fips,
            "county_fips": county_fips,
            "fips": full_fips,
            "region_code": row[3].strip(),
            "division_code": row[4].strip(),
            "county_name": row[5].strip(),
            "estimates_with_imputation": est,
            "reported_only": rep,
            "totals_estimated": {
                "buildings": total_est_bldgs,
                "units": total_est_units,
                "valuation_raw": total_est_val,
                "implied_val_per_unit_raw": (
                    round(total_est_val / total_est_units, 2)
                    if total_est_val is not None and total_est_units is not None and total_est_units > 0
                    else None
                ),
                # True when any estimated component field is unknown (suppressed/missing).
                "partial": bool(unknown_components),
                "unknown_components": unknown_components,
                # Sum of the known components only (lower bound, never the total).
                "known_partial_sums": {
                    "buildings": partial_est_bldgs,
                    "units": partial_est_units,
                    "valuation_raw": partial_est_val,
                },
            },
        })
    return records


def _sum_total(values: Sequence[Optional[int]]) -> Optional[int]:
    """Full total: None (blank) if ANY component is unknown.

    Standing Pineapple rule: unknown numbers are BLANK, never 0. A suppressed
    (e.g. 'D') or missing component stays None in its triplet, and a total is
    only a total when every component is known — any unknown blanks the total.
    The sum of the known components is kept separately as a partial sum (see
    _sum_known), never presented as the total.
    """
    if any(v is None for v in values):
        return None
    return sum(values)


def _sum_known(values: Sequence[Optional[int]]) -> Optional[int]:
    """Sum of the known components only; None when none are known.

    This is a lower-bound partial sum, never the total — see _sum_total.
    """
    known = [v for v in values if v is not None]
    if not known:
        return None
    return sum(known)


def _fetch_text(url: str, timeout: int = 30) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {
                "ok": True,
                "status": resp.status,
                "url": url,
                "body": resp.read().decode("utf-8", errors="replace"),
                "retrieved_at_utc": utc_now_iso(),
            }
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
        return {
            "ok": False,
            "status": getattr(exc, "code", None),
            "url": url,
            "body": "",
            "error": f"{type(exc).__name__}: {exc}",
            "retrieved_at_utc": utc_now_iso(),
        }


def collect_census_bps(
    *,
    year: int,
    month: Optional[int] = None,
    mode: str = "current",
    target_fips: Optional[Sequence[str]] = DEFAULT_TARGET_FIPS,
    fixture_path: Optional[Path] = None,
    fetcher: Callable[[str], Dict[str, Any]] = _fetch_text,
) -> Dict[str, Any]:
    """Fetch and parse a Census BPS county flat file for Starr County + RGV peers."""
    if fixture_path is not None:
        text = fixture_path.read_text(encoding="utf-8")
        records = parse_bps_county_text(text, target_fips=target_fips)
        return {
            "sensor_id": "SENSOR-28",
            "sensor_name": "US Census Building Permits Survey (County Flat Files)",
            "source_url": str(fixture_path),
            "provenance": "REPORTED",
            "retrieved_at_utc": utc_now_iso(),
            "record_count": len(records),
            "records": records,
            "caveats": [
                "Parsed from local fixture (offline mode).",
                "Residential new privately-owned housing units only (excludes commercial/remodels).",
                "Valuation unit check: 2004 cntyasc.pdf cites thousands of dollars, while 2025-2026 county files report whole dollars; check implied_val_per_unit_raw before scaling.",
            ],
            "error": None,
        }

    url = build_bps_url(year=year, month=month, mode=mode)
    resp = fetcher(url)
    if not resp.get("ok"):
        return {
            "sensor_id": "SENSOR-28",
            "sensor_name": "US Census Building Permits Survey (County Flat Files)",
            "source_url": url,
            "provenance": "UNKNOWN",
            "retrieved_at_utc": resp.get("retrieved_at_utc") or utc_now_iso(),
            "record_count": 0,
            "records": [],
            "caveats": [],
            "error": resp.get("error"),
        }

    records = parse_bps_county_text(resp["body"], target_fips=target_fips)
    return {
        "sensor_id": "SENSOR-28",
        "sensor_name": "US Census Building Permits Survey (County Flat Files)",
        "source_url": url,
        "provenance": "VERIFIED",
        "retrieved_at_utc": resp.get("retrieved_at_utc") or utc_now_iso(),
        "record_count": len(records),
        "records": records,
        "caveats": [
            "Residential new privately-owned housing units only (excludes commercial/remodels).",
            "Use ytd (coYYMMy.txt) or annual (coYYYYa.txt) rather than summing monthly current files when late reports matter.",
            "Valuation unit check: 2004 cntyasc.pdf cites thousands of dollars, while 2025-2026 county files report whole dollars; check implied_val_per_unit_raw before scaling.",
        ],
        "error": None,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch Census BPS County residential building permits.")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--month", type=int, default=9)
    parser.add_argument("--mode", choices=("current", "ytd", "annual"), default="current")
    parser.add_argument("--fixture", type=Path, help="Parse a local co*.txt fixture")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)
    res = collect_census_bps(year=args.year, month=args.month, mode=args.mode, fixture_path=args.fixture)
    out_text = json.dumps(res, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
