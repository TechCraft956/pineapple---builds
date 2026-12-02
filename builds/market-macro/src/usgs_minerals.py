"""Sensor #67 — USGS Mineral Commodity Summaries (MCS) 2026 Collector.

Official keyless USGS ScienceBase Data Release (published Sept 18, 2026, CC0 1.0):
- DOI: 10.5066/P1WKQ63T
- ScienceBase Item JSON: https://www.sciencebase.gov/catalog/item/69837e43b66b01367d7ec7c7?format=json
  Dynamically discovers attached CSV download URLs (e.g., MCS2026_Commodities_Data.csv and world data CSVs)
  without hardcoding brittle ScienceBase file-hash URLs.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .common import (
    PROVENANCE_REPORTED,
    PROVENANCE_UNKNOWN,
    PROVENANCE_VERIFIED,
    clean_float,
    clean_str,
    http_request,
    make_envelope,
)

SCIENCEBASE_ITEM_ID = "69837e43b66b01367d7ec7c7"
SCIENCEBASE_ITEM_URL = f"https://www.sciencebase.gov/catalog/item/{SCIENCEBASE_ITEM_ID}?format=json"

DEFAULT_FOCUS_COMMODITIES = (
    "LITHIUM",
    "COPPER",
    "SILVER",
    "GOLD",
    "RARE EARTHS",
    "COBALT",
    "NICKEL",
    "GALLIUM",
    "GERMANIUM",
    "GRAPHITE",
    "URANIUM",
    "TUNGSTEN",
)


def discover_mcs_csv_files(item_json: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract attached CSV download URLs from a ScienceBase catalog item JSON response."""
    found: List[Dict[str, str]] = []
    for f in item_json.get("files") or []:
        if not isinstance(f, dict):
            continue
        name = clean_str(f.get("name")) or ""
        url = clean_str(f.get("url"))
        if url and name.lower().endswith(".csv"):
            found.append({"name": name, "url": url})
    return found


def parse_mcs_csv_text(
    csv_text: str,
    *,
    commodities: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Parse USGS MCS World Data or Salient Statistics CSV with resilient header matching."""
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return []

    focus_upper = {c.strip().upper() for c in commodities} if commodities else None
    rows: List[Dict[str, Any]] = []

    for raw in reader:
        # Case-insensitive key map
        cmap = {k.strip().lower(): v for k, v in raw.items() if k is not None}
        commodity = clean_str(cmap.get("commodity") or cmap.get("mineral") or cmap.get("source"))
        if not commodity:
            continue
        if focus_upper and not any(tok in commodity.upper() for tok in focus_upper):
            continue

        # Capture dynamic numeric year / production / reserves / import-reliance columns
        metrics: Dict[str, Any] = {}
        for k, v in raw.items():
            if k is None:
                continue
            kl = k.strip().lower()
            if kl in ("source", "commodity", "mineral", "country", "type", "unit_msr", "units", "statistics_detail", "notes"):
                continue
            num = clean_float(v)
            metrics[k.strip()] = num if num is not None else clean_str(v)

        rows.append({
            "commodity": commodity,
            "country": clean_str(cmap.get("country")),
            "type": clean_str(cmap.get("type") or cmap.get("statistics_detail")),
            "unit": clean_str(cmap.get("unit_msr") or cmap.get("units")),
            "notes": clean_str(cmap.get("notes")),
            "metrics": metrics,
        })
    return rows


def collect_usgs_minerals(
    *,
    commodities: Optional[Sequence[str]] = DEFAULT_FOCUS_COMMODITIES,
    csv_path: Optional[Path] = None,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
) -> Dict[str, Any]:
    """Discover and parse USGS MCS 2026 CSV tables from ScienceBase (or a local CSV file)."""
    if csv_path is not None:
        text = csv_path.read_text(encoding="utf-8-sig")
        records = parse_mcs_csv_text(text, commodities=commodities)
        return make_envelope(
            sensor_id="SENSOR-67",
            sensor_name="USGS Mineral Commodity Summaries 2026",
            source_url=str(csv_path),
            provenance=PROVENANCE_REPORTED,
            records=records,
            caveats=["Parsed from local CSV file (offline mode)."],
        )

    item_resp = fetcher(SCIENCEBASE_ITEM_URL)
    if not item_resp.get("ok"):
        return make_envelope(
            sensor_id="SENSOR-67",
            sensor_name="USGS Mineral Commodity Summaries 2026",
            source_url=SCIENCEBASE_ITEM_URL,
            provenance=PROVENANCE_UNKNOWN,
            records=[],
            retrieved_at_utc=item_resp.get("retrieved_at_utc"),
            error=f"ScienceBase item lookup failed: {item_resp.get('error')}",
        )

    try:
        item_json = json.loads(item_resp["body"])
    except json.JSONDecodeError as exc:
        return make_envelope(
            sensor_id="SENSOR-67",
            sensor_name="USGS Mineral Commodity Summaries 2026",
            source_url=SCIENCEBASE_ITEM_URL,
            provenance=PROVENANCE_UNKNOWN,
            records=[],
            retrieved_at_utc=item_resp.get("retrieved_at_utc"),
            error=f"Invalid ScienceBase JSON: {exc}",
        )

    csv_files = discover_mcs_csv_files(item_json)
    if not csv_files:
        return make_envelope(
            sensor_id="SENSOR-67",
            sensor_name="USGS Mineral Commodity Summaries 2026",
            source_url=SCIENCEBASE_ITEM_URL,
            provenance=PROVENANCE_UNKNOWN,
            records=[],
            retrieved_at_utc=item_resp.get("retrieved_at_utc"),
            error="No CSV attachments found on ScienceBase item 69837e43b66b01367d7ec7c7",
        )

    # Prefer combined commodities/world CSVs
    all_records: List[Dict[str, Any]] = []
    errors: List[str] = []
    last_retrieved = item_resp.get("retrieved_at_utc")
    for f in csv_files:
        resp = fetcher(f["url"])
        last_retrieved = resp.get("retrieved_at_utc") or last_retrieved
        if not resp.get("ok"):
            errors.append(f"{f['name']}: {resp.get('error')}")
            continue
        parsed = parse_mcs_csv_text(resp["body"], commodities=commodities)
        for rec in parsed:
            rec["source_file"] = f["name"]
        all_records.extend(parsed)

    provenance = PROVENANCE_VERIFIED if all_records and not errors else (PROVENANCE_REPORTED if all_records else PROVENANCE_UNKNOWN)
    return make_envelope(
        sensor_id="SENSOR-67",
        sensor_name="USGS Mineral Commodity Summaries 2026",
        source_url=SCIENCEBASE_ITEM_URL,
        provenance=provenance,
        records=all_records,
        retrieved_at_utc=last_retrieved,
        caveats=[
            "USGS MCS 2026 publishes annual figures (2021-2025); non-numeric flags like 'W' (withheld) are preserved as strings, never zero-filled.",
        ],
        error="; ".join(errors) if errors else None,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Collect USGS Mineral Commodity Summaries 2026 CSV data.")
    parser.add_argument("--fixture", type=Path, help="Parse a local MCS CSV file")
    parser.add_argument("--all", action="store_true", help="Include all 90+ commodities instead of critical-minerals focus list")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)
    res = collect_usgs_minerals(
        commodities=None if args.all else DEFAULT_FOCUS_COMMODITIES,
        csv_path=args.fixture,
    )
    out_text = json.dumps(res, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
