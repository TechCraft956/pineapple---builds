# Production Sensor `#28` — Census BPS County Permits (`src/census_bps.py`)

Drop-in addition to `builds/regional-capital/` (non-colliding with Wave 2–4 files).

- **Source (keyless):** `https://www2.census.gov/econ/bps/County/` (`co<YYMM>c.txt`, `co<YYMM>y.txt`, `co<YYYY>a.txt`) — bypasses the May 2026 `api.census.gov` key mandate.
- **Default Filter:** Starr County (`48427`) + RGV peers (Hidalgo `48215`, Cameron `48061`, Willacy `48489`).
- **Null rule (QA fix 2026-11-27, strict):** suppressed/missing component values (e.g. `D`) parse as `None` and stay `None` — unknown numbers are BLANK, never 0. A total is `None` when ANY component is unknown; the sum of the known components is kept separately in `known_partial_sums`, and `partial`/`unknown_components` flag partially-known totals.
- **Smoke Commands:**
```bash
cd ~/workspace/pineapple/builds/regional-capital
python3 -m unittest tests/test_census_bps.py -v
python3 -m src.census_bps --year 2026 --month 9 --mode current
```
- **Suggested Activation Cadence:** Weekly (Monday).
