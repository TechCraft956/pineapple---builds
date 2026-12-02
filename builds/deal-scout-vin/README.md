# Pineapple — Deal Scout Vehicle Verification (`builds/deal-scout-vin`)

Stdlib-only Python collectors for Deal Scout & Auction Watch vehicle/equipment verification. Zero API keys, zero paid dependencies.

## Sensors Included
1. **Sensor `#94` — NHTSA vPIC 50-VIN Batch Decoder (`src/vpic_batch.py`)**
   - Endpoint: `POST https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/` (keyless; verified HTTP 200 live 2026-11-26 on `RESULT-CLAUDE-20261126-002`).
   - Auto-chunks VIN lists into <=50 VIN batches with 0.5s pacing, supports partial VINs (`*`) and optional `,YEAR` suffixes, normalizes `Not Applicable`/empty strings to `null`, and flags `is_trailer`, `is_class_8`, and `is_pre_emissions_diesel` (`<=2007` diesel).
2. **Sensor `#105` (Wave 10 Deficit Sweep) — NHTSA Vehicle Complaints (`src/nhtsa_complaints.py`)**
   - Endpoints: `GET https://api.nhtsa.gov/complaints/complaintsByVehicle` + `GET https://api.nhtsa.gov/products/vehicle/models?issueType=c&max=1000`.
   - Resolves vPIC-to-Complaints model name mismatches (e.g., `F-150` -> cab variants), deduplicates by `odiNumber`, treats HTTP 400 empty payloads cleanly, and strips sentinel dates (`12/31/1969`, pre-1980).

## Quick Smoke Commands (Muse / Codex Windows)
```bash
cd ~/workspace/pineapple/builds/deal-scout-vin
python3 -m unittest discover -s tests -v
python3 -m src.vpic_batch 1HGCM82633A004352
python3 -m src.nhtsa_complaints --make HONDA --model ACCORD --year 2003
```

## Suggested Activation Cadence
- **On sweep** (invoked per new Deal Scout / Auction Watch truck or trailer listing; no standalone cron required).
