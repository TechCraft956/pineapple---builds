# Pineapple — Wave 10 Market/Macro Collectors (`builds/market-macro`)

Stdlib-only Python collectors for Wave 10 keyless commodities, crypto on-chain, and Texas municipal debt sensors. Zero API keys, zero paid dependencies.

## Sensors Included
1. **Sensor `#67` — USGS Mineral Commodity Summaries 2026 (`src/usgs_minerals.py`)**
   - Dynamically discovers attached CSVs from USGS ScienceBase item `69837e43b66b01367d7ec7c7` (DOI `10.5066/P1WKQ63T`, published Sept 18, 2026) and filters critical minerals (`Lithium`, `Copper`, `Silver`, `Rare Earths`, `Cobalt`, `Nickel`, `Uranium`, etc.) while preserving withheld (`W`) flags without zero-filling.
2. **Sensor `#68` — Crypto On-Chain & Stablecoins (`src/crypto_onchain.py`)**
   - Keyless DeFiLlama (`/v2/chains`, `/stablecoins`, `/overview/dexs`) + CoinGecko (`/api/v3/simple/price`, batched single call under ~5/min IP limit). Excludes DeFiLlama yield pools (moved behind paid API Nov 13, 2026). Flags USD stablecoin depegs >= 1% on >= $50M supply. Market intelligence only — no trading.
3. **Sensor `#71` — Texas BRB Local Government Debt (`src/tx_brb_debt.py`)**
   - Keyless Texas Open Data Portal Socrata SODA JSON APIs (`dyv5-3bjd` by local government + `5qgg-ex6n` by issuance), pre-filtered for Starr County, Rio Grande City, Roma, La Grulla, and San Isidro.
   - Pagination (QA fix 2026-11-27): each dataset is fetched with `$limit`/`$offset` pages until complete; the `$select=count(*)` total for the filter is recorded against fetched rows in the output `summary` (`local_gov_total`/`issuance_total`, `complete` True only when fetched reaches the known total for both datasets). `--limit` sets the page size (default 500).

## Quick Smoke Commands (Muse / Codex Windows)
```bash
cd ~/workspace/pineapple/builds/market-macro
python3 -m unittest discover -s tests -v
python3 -m src.tx_brb_debt
python3 -m src.crypto_onchain
python3 -m src.usgs_minerals
```

## Suggested Activation Cadence
- `#67` USGS Minerals: **Monthly**
- `#68` Crypto On-Chain & Stablecoins: **Hourly**
- `#71` TX BRB Local Debt: **Monthly**
