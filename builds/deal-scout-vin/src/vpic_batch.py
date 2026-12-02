"""Sensor #94 — NHTSA vPIC 50-VIN Batch Decoder for Deal Scout & Auction Watch.

Endpoint (keyless, verified HTTP 200 on 2026-11-26):
    POST https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/
    Content-Type: application/x-www-form-urlencoded
    Body: data=vin1,yr1;vin2,yr2&format=json  (max 50 VINs per request)

Design rules:
- Stdlib Python only; zero keys, zero spend.
- Auto-chunks arbitrary VIN lists into <=50 VIN batches with configurable pacing.
- Normalizes empty strings and "Not Applicable" to None (never zero-fills).
- Preserves check-digit warnings (ErrorCode "1") while still extracting decoded fields.
- Flags pre-emissions Class 8 / commercial truck & trailer specs useful to Deal Scout.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
import urllib.parse
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from .common import (
    PROVENANCE_REPORTED,
    PROVENANCE_UNKNOWN,
    PROVENANCE_VERIFIED,
    clean_float,
    clean_int,
    clean_str,
    http_request,
    make_envelope,
)

VPIC_BATCH_URL = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/"
MAX_BATCH_SIZE = 50
DEFAULT_PACE_SEC = 0.5

VinInput = Union[str, Tuple[str, Optional[int]], Dict[str, Any]]


def normalize_vin_inputs(items: Sequence[VinInput]) -> List[Tuple[str, Optional[int]]]:
    """Normalize string, (vin, year), or dict inputs into deduplicated (VIN, model_year) tuples."""
    seen = set()
    normalized: List[Tuple[str, Optional[int]]] = []
    for item in items:
        vin_raw: Optional[str] = None
        year_raw: Optional[int] = None
        if isinstance(item, str):
            parts = [p.strip() for p in item.split(",")]
            vin_raw = parts[0]
            if len(parts) > 1 and parts[1]:
                year_raw = clean_int(parts[1])
        elif isinstance(item, tuple):
            vin_raw = str(item[0]).strip()
            year_raw = clean_int(item[1]) if len(item) > 1 else None
        elif isinstance(item, dict):
            vin_raw = clean_str(item.get("vin") or item.get("VIN"))
            year_raw = clean_int(item.get("model_year") or item.get("year") or item.get("ModelYear"))

        if not vin_raw:
            continue
        vin_clean = vin_raw.strip().upper().replace(" ", "")
        key = (vin_clean, year_raw)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(key)
    return normalized


def build_batch_payload(batch: Sequence[Tuple[str, Optional[int]]]) -> bytes:
    """Build application/x-www-form-urlencoded POST body for DecodeVINValuesBatch."""
    if not batch:
        raise ValueError("VIN batch cannot be empty")
    if len(batch) > MAX_BATCH_SIZE:
        raise ValueError(f"Batch exceeds NHTSA vPIC limit of {MAX_BATCH_SIZE} VINs")
    entries = [f"{vin},{year}" if year is not None else vin for vin, year in batch]
    return urllib.parse.urlencode({"data": ";".join(entries), "format": "json"}).encode("utf-8")


def parse_vpic_record(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Parse one flat object from vPIC Results[] into a Deal Scout-ready vehicle baseline."""
    error_code_raw = clean_str(raw.get("ErrorCode")) or "0"
    error_codes = [c.strip() for c in error_code_raw.split(",") if c.strip()]
    primary_code = error_codes[0] if error_codes else "0"

    model_year = clean_int(raw.get("ModelYear"))
    gvwr = clean_str(raw.get("GVWR"))
    fuel_primary = clean_str(raw.get("FuelTypePrimary"))
    vehicle_type = clean_str(raw.get("VehicleType"))

    # Deal Scout / Auction Watch helper flags (heuristic context only, never legal certification)
    is_trailer = bool(vehicle_type and "TRAILER" in vehicle_type.upper())
    is_class_8 = bool(gvwr and "Class 8" in gvwr)
    is_pre_emissions_diesel = bool(
        model_year is not None
        and model_year <= 2007
        and fuel_primary
        and "DIESEL" in fuel_primary.upper()
    )

    if primary_code == "0":
        decode_status = "OK"
    elif primary_code == "1":
        decode_status = "CHECK_DIGIT_WARNING"
    else:
        decode_status = "DECODE_ERROR"

    return {
        "vin": clean_str(raw.get("VIN")),
        "decode_status": decode_status,
        "error_code": error_code_raw,
        "error_text": clean_str(raw.get("ErrorText")),
        "suggested_vin": clean_str(raw.get("SuggestedVIN")),
        "model_year": model_year,
        "make": clean_str(raw.get("Make")),
        "model": clean_str(raw.get("Model")),
        "trim": clean_str(raw.get("Trim")),
        "series": clean_str(raw.get("Series")),
        "manufacturer": clean_str(raw.get("Manufacturer")),
        "vehicle_type": vehicle_type,
        "body_class": clean_str(raw.get("BodyClass")),
        "body_cab_type": clean_str(raw.get("BodyCabType")),
        "gvwr": gvwr,
        "gvwr_to": clean_str(raw.get("GVWR_to")),
        "axles": clean_int(raw.get("Axles")),
        "drive_type": clean_str(raw.get("DriveType")),
        "brake_system_type": clean_str(raw.get("BrakeSystemType")),
        "engine_cylinders": clean_int(raw.get("EngineCylinders")),
        "displacement_l": clean_float(raw.get("DisplacementL")),
        "engine_hp": clean_float(raw.get("EngineHP")),
        "engine_manufacturer": clean_str(raw.get("EngineManufacturer")),
        "engine_model": clean_str(raw.get("EngineModel")),
        "fuel_type_primary": fuel_primary,
        "transmission_style": clean_str(raw.get("TransmissionStyle")),
        "transmission_speeds": clean_int(raw.get("TransmissionSpeeds")),
        "trailer_type": clean_str(raw.get("TrailerType")),
        "trailer_body_type": clean_str(raw.get("TrailerBodyType")),
        "trailer_length": clean_str(raw.get("TrailerLength")),
        "plant_city": clean_str(raw.get("PlantCity")),
        "plant_state": clean_str(raw.get("PlantState")),
        "plant_country": clean_str(raw.get("PlantCountry")),
        "flags": {
            "is_trailer": is_trailer,
            "is_class_8": is_class_8,
            "is_pre_emissions_diesel": is_pre_emissions_diesel,
        },
    }


def decode_vin_batch(
    vins: Sequence[VinInput],
    *,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
    pace_sec: float = DEFAULT_PACE_SEC,
    batch_size: int = MAX_BATCH_SIZE,
) -> Dict[str, Any]:
    """Decode any number of VINs in <=50 VIN batches via NHTSA vPIC."""
    if batch_size < 1 or batch_size > MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")

    normalized = normalize_vin_inputs(vins)
    if not normalized:
        return make_envelope(
            sensor_id="SENSOR-94",
            sensor_name="NHTSA vPIC 50-VIN Batch Decoder",
            source_url=VPIC_BATCH_URL,
            provenance=PROVENANCE_UNKNOWN,
            records=[],
            caveats=["No valid VINs provided."],
        )

    decoded: List[Dict[str, Any]] = []
    errors: List[str] = []
    last_retrieved: Optional[str] = None

    chunks = [normalized[i : i + batch_size] for i in range(0, len(normalized), batch_size)]
    for idx, chunk in enumerate(chunks):
        if idx > 0 and pace_sec > 0:
            time.sleep(pace_sec)
        payload = build_batch_payload(chunk)
        resp = fetcher(
            VPIC_BATCH_URL,
            method="POST",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        last_retrieved = resp.get("retrieved_at_utc") or last_retrieved
        if not resp.get("ok"):
            errors.append(f"Batch {idx + 1}: {resp.get('error', 'request failed')}")
            continue
        try:
            body_json = json.loads(resp["body"])
        except json.JSONDecodeError as exc:
            errors.append(f"Batch {idx + 1}: invalid JSON ({exc})")
            continue
        results = body_json.get("Results")
        if not isinstance(results, list):
            errors.append(f"Batch {idx + 1}: missing Results array")
            continue
        for row in results:
            if isinstance(row, dict):
                decoded.append(parse_vpic_record(row))

    provenance = PROVENANCE_VERIFIED if decoded and not errors else (PROVENANCE_REPORTED if decoded else PROVENANCE_UNKNOWN)
    return make_envelope(
        sensor_id="SENSOR-94",
        sensor_name="NHTSA vPIC 50-VIN Batch Decoder",
        source_url=VPIC_BATCH_URL,
        provenance=provenance,
        records=decoded,
        retrieved_at_utc=last_retrieved,
        caveats=[
            "vPIC decodes factory-encoded VIN metadata; verify physical title/odometer/engine swap on auction lots.",
            "ErrorCode 1 indicates a check-digit mismatch; fields may still decode from WMI/VDS.",
        ],
        error="; ".join(errors) if errors else None,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Decode up to N VINs via NHTSA vPIC batch API (<=50/req).")
    parser.add_argument("vins", nargs="*", help="VINs or VIN,YEAR pairs (e.g. 1HGCM82633A004352)")
    parser.add_argument("--fixture", type=Path, help="Parse a local JSON fixture instead of live HTTP")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)

    if args.fixture:
        raw = json.loads(args.fixture.read_text(encoding="utf-8"))
        records = [parse_vpic_record(r) for r in raw.get("Results", [])]
        result = make_envelope(
            sensor_id="SENSOR-94",
            sensor_name="NHTSA vPIC 50-VIN Batch Decoder",
            source_url=str(args.fixture),
            provenance=PROVENANCE_REPORTED,
            records=records,
            caveats=["Parsed from local fixture (offline mode)."],
        )
    else:
        result = decode_vin_batch(args.vins)

    out_text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not result.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
