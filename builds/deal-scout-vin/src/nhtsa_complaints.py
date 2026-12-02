"""Sensor #105 (Wave 10 Deficit Sweep) — NHTSA Vehicle Complaints Collector.

Keyless endpoints:
    GET https://api.nhtsa.gov/products/vehicle/models?modelYear={YEAR}&make={MAKE}&issueType=c&max=1000
    GET https://api.nhtsa.gov/complaints/complaintsByVehicle?make={MAKE}&model={MODEL}&modelYear={YEAR}

Why this belongs in Deal Scout / Auction Watch:
- Sensor #50 covers NHTSA safety recalls, but recalls only trigger after formal campaigns.
- Owner complaints reveal recurring engine, transmission, frame, electrical, and brake failure patterns
  before bidding on used pickups, Class 8 trucks, or trailers.

Edge cases handled per 2026 NHTSA API behavior:
- HTTP 400 with {"count":0,"results":[]} is treated as a clean 0-record response (not a crash).
- vPIC model names often differ from Complaints model names (e.g. "F-150" vs "F-150 SUPER CREW"):
  resolve_complaint_models() queries NHTSA's model-list endpoint and matches exact/prefix variants,
  then deduplicates complaints across variants by odiNumber.
- Sanitizes known upstream date sentinels (12/31/1969, 1901-*, year < 1980) to None.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Sequence

from .common import (
    PROVENANCE_REPORTED,
    PROVENANCE_UNKNOWN,
    PROVENANCE_VERIFIED,
    clean_int,
    clean_str,
    http_request,
    make_envelope,
)

COMPLAINTS_URL = "https://api.nhtsa.gov/complaints/complaintsByVehicle"
MODELS_URL = "https://api.nhtsa.gov/products/vehicle/models"


def sanitize_nhtsa_date(raw: Any) -> Optional[str]:
    """Parse MM/DD/YYYY into ISO YYYY-MM-DD, rejecting known NHTSA sentinel/typo dates."""
    text = clean_str(raw)
    if not text:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.year < 1980 or dt.year > 2035:
                return None
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_complaint_record(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize one NHTSA complaint object."""
    comps_raw = clean_str(raw.get("components")) or ""
    components = [c.strip() for c in comps_raw.split(",") if c.strip()]
    return {
        "odi_number": clean_int(raw.get("odiNumber")),
        "manufacturer": clean_str(raw.get("manufacturer")),
        "crash": bool(raw.get("crash")),
        "fire": bool(raw.get("fire")),
        "injuries": clean_int(raw.get("numberOfInjuries")) or 0,
        "deaths": clean_int(raw.get("numberOfDeaths")) or 0,
        "date_of_incident": sanitize_nhtsa_date(raw.get("dateOfIncident")),
        "date_complaint_filed": sanitize_nhtsa_date(raw.get("dateComplaintFiled")),
        "components": components,
        "summary": clean_str(raw.get("summary")),
        "vin_prefix": clean_str(raw.get("vin")),
    }


def summarize_complaints(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute Deal Scout risk metrics from normalized complaint records."""
    comp_counts: Counter[str] = Counter()
    crashes = 0
    fires = 0
    injuries = 0
    deaths = 0
    for rec in records:
        if rec.get("crash"):
            crashes += 1
        if rec.get("fire"):
            fires += 1
        injuries += int(rec.get("injuries") or 0)
        deaths += int(rec.get("deaths") or 0)
        for comp in rec.get("components") or []:
            comp_counts[comp] += 1

    return {
        "total_complaints": len(records),
        "crash_count": crashes,
        "fire_count": fires,
        "total_injuries": injuries,
        "total_deaths": deaths,
        "top_components": [{"component": k, "count": v} for k, v in comp_counts.most_common(10)],
    }


def resolve_complaint_models(
    make: str,
    model: str,
    model_year: int,
    *,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
) -> List[str]:
    """Resolve vPIC model string to valid NHTSA complaints model names (exact or prefix match)."""
    qs = urllib.parse.urlencode(
        {"modelYear": int(model_year), "make": make.strip(), "issueType": "c", "max": 1000}
    )
    resp = fetcher(f"{MODELS_URL}?{qs}", allow_http_400=True)
    if not resp.get("ok"):
        return [model.strip()]
    try:
        payload = json.loads(resp["body"])
    except json.JSONDecodeError:
        return [model.strip()]

    target = model.strip().upper()
    candidates: List[str] = []
    for row in payload.get("results") or []:
        m = clean_str(row.get("model"))
        if not m:
            continue
        m_upper = m.upper()
        if m_upper == target or m_upper.startswith(target + " ") or m_upper.startswith(target + "-"):
            if m not in candidates:
                candidates.append(m)
    return candidates or [model.strip()]


def fetch_vehicle_complaints(
    make: str,
    model: str,
    model_year: int,
    *,
    resolve_variants: bool = True,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
) -> Dict[str, Any]:
    """Fetch and deduplicate NHTSA complaints for a vehicle make/model/year."""
    year_int = int(model_year)
    models = (
        resolve_complaint_models(make, model, year_int, fetcher=fetcher)
        if resolve_variants
        else [model.strip()]
    )

    by_odi: Dict[Any, Dict[str, Any]] = {}
    errors: List[str] = []
    last_retrieved: Optional[str] = None
    queried_urls: List[str] = []

    for m in models:
        qs = urllib.parse.urlencode({"make": make.strip(), "model": m, "modelYear": year_int})
        url = f"{COMPLAINTS_URL}?{qs}"
        queried_urls.append(url)
        resp = fetcher(url, allow_http_400=True)
        last_retrieved = resp.get("retrieved_at_utc") or last_retrieved
        if not resp.get("ok"):
            errors.append(f"{m}: {resp.get('error', 'request failed')}")
            continue
        try:
            payload = json.loads(resp["body"])
        except json.JSONDecodeError as exc:
            errors.append(f"{m}: invalid JSON ({exc})")
            continue
        for row in payload.get("results") or []:
            if not isinstance(row, dict):
                continue
            parsed = parse_complaint_record(row)
            key = parsed["odi_number"] if parsed["odi_number"] is not None else len(by_odi)
            by_odi[key] = parsed

    records = list(by_odi.values())
    provenance = PROVENANCE_VERIFIED if not errors else (PROVENANCE_REPORTED if records else PROVENANCE_UNKNOWN)
    env = make_envelope(
        sensor_id="SENSOR-105",
        sensor_name="NHTSA Vehicle Complaints (Wave 10 Deficit Sweep)",
        source_url=queried_urls[0] if queried_urls else COMPLAINTS_URL,
        provenance=provenance,
        records=records,
        retrieved_at_utc=last_retrieved,
        caveats=[
            "Owner-reported complaints are unverified defect signals; cross-check with NHTSA recalls (#50) and physical inspection.",
            "Sentinel incident dates (e.g., 12/31/1969, pre-1980) are normalized to null.",
        ],
        error="; ".join(errors) if errors else None,
    )
    env["query"] = {"make": make, "model": model, "model_year": year_int, "resolved_models": models}
    env["summary"] = summarize_complaints(records)
    return env


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch NHTSA vehicle complaints by make/model/year.")
    parser.add_argument("--make", required=False, default="FORD")
    parser.add_argument("--model", required=False, default="F-150")
    parser.add_argument("--year", type=int, required=False, default=2015)
    parser.add_argument("--fixture", type=Path, help="Parse a local JSON fixture instead of live HTTP")
    parser.add_argument("--no-resolve", action="store_true", help="Skip model-variant resolution")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)

    if args.fixture:
        raw = json.loads(args.fixture.read_text(encoding="utf-8"))
        records = [parse_complaint_record(r) for r in raw.get("results", [])]
        result = make_envelope(
            sensor_id="SENSOR-105",
            sensor_name="NHTSA Vehicle Complaints (Wave 10 Deficit Sweep)",
            source_url=str(args.fixture),
            provenance=PROVENANCE_REPORTED,
            records=records,
            caveats=["Parsed from local fixture (offline mode)."],
        )
        result["summary"] = summarize_complaints(records)
    else:
        result = fetch_vehicle_complaints(args.make, args.model, args.year, resolve_variants=not args.no_resolve)

    out_text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not result.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
