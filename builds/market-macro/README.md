# Market & Macro — Pineapple Waves 5–6

SEC EDGAR filings, central-bank policy rates, FX, FINRA margin
debt, short-sale activity, off-exchange prints, dividends/splits/
buybacks, and ETF holdings. All collectors are read-only, keyless,
stdlib-only, $0. No signups, no keys, no spend, no account creation.

## Sensors

| # | Collector | Source | Status (2026-11-26) |
|---|---|---|---|
| 18 | `insider.py` | SEC EDGAR daily master index + submissions JSON | BUILT |
| 60 | `events_8k.py` | SEC EDGAR daily master index + submissions JSON | BUILT |
| 62 | `ipo_pipeline.py` | SEC EDGAR daily master index | BUILT |
| 64 | `rates_fx.py` | BIS Stats API v2 (WS_CBPOL) + ECB Data Services | BUILT |
| 103 | `margin_debt.py` | FINRA margin-statistics XLSX | BUILT (Wave 5 deficit sweep) |
| 17 | `regsho.py` | FINRA Reg SHO daily files + Nasdaq short-interest JSON | BUILT (Wave 6) |
| 16 | `ats.py` | FINRA api.finra.org weeklySummary (GET) | PARTIAL (Wave 6 — data frozen at 2023-11-06) |
| 61 | `dividends.py` | Nasdaq dividends/calendars JSON + EDGAR inline XBRL | BUILT (Wave 6) |
| 65 | `etf_flows.py` | SEC Form N-PORT (EDGAR); ICI flows BLOCKED (403) | PARTIAL (Wave 6 — holdings only) |
| 67 | `src/usgs_minerals.py` | USGS MCS 2026 (ScienceBase item 69837e43b66b01367d7ec7c7) | BUILT (Wave 10, Gemini) |
| 68 | `src/crypto_onchain.py` | DeFiLlama free API + CoinGecko keyless | BUILT (Wave 10, Gemini) |
| 71 | `src/tx_brb_debt.py` | Texas Open Data Portal Socrata (dyv5-3bjd + 5qgg-ex6n) | BUILT (Wave 10, Gemini) |

Layout note: Waves 5–6 collectors live flat at the package root
(`insider.py`, `regsho.py`, …). Wave 10 collectors (Gemini) live under
`src/` with their own `fixtures/` — `src/usgs_minerals.py`,
`src/crypto_onchain.py`, `src/tx_brb_debt.py`, tested by
`tests/test_market_macro.py`. Full Wave 10 notes: `README_WAVE10.md`.

Shared client: `edgar.py` (User-Agent, 10 req/s throttle, master-index
parsing, submissions, Form 4 XML, 8-K item extraction).

## Run

```sh
cd builds/market-macro
python3 insider.py --days 5 --max-form4 25 --out evidence/insider_run_20261126.json
python3 events_8k.py --days 5 --max-items 20 --out evidence/events_8k_run_20261126.json
python3 ipo_pipeline.py --days 5 --out evidence/ipo_pipeline_run_20261126.json
python3 rates_fx.py --last-n 3 --out evidence/rates_fx_run_20261126.json
python3 margin_debt.py --months 12 --out evidence/margin_debt_run_20261126.json
python3 regsho.py --out evidence/regsho_run_20261126.json
python3 ats.py --out evidence/ats_run_20261126.json
python3 dividends.py --out evidence/dividends_run_20261126.json
python3 etf_flows.py --out evidence/etf_flows_run_20261126.json   # slow (~12 min)
```

## Tests

```sh
python3 -m unittest discover -s tests -v   # 63 tests, offline fixtures only
```

## Live evidence (2026-11-26, Thanksgiving Day)

- **#18 — 3,928 observations.** Form 4 filings Nov 23–25: 1,347 / 1,389 /
  1,140 (Nov 22 was a Sunday, Nov 26 index not yet posted — HTTP 403,
  recorded UNKNOWN). 37 13F-HR filings. 52 insider transactions parsed
  from 25 Form 4 XMLs (11 open-market buys P, 25 sells S, rest F/D/M
  codes). Watchlist (12 large-cap CIKs): 120 recent Form 4 / 13F-HR
  filings.
- **#60 — 683 8-K filings** (Nov 23–25: 245 / 253 / 185). 20 parsed
  for items: 9.01 ×12, 1.01 ×5, 7.01 ×5, 8.01 ×4, 5.02 ×4.
  Watchlist: 60 recent 8-Ks.
- **#62 — 170 pipeline filings** (Nov 23–25: 35 / 77 / 58): S-1 15,
  S-1/A 11, F-1 5, F-1/A 6, S-4 9, S-4/A 5, 424B4 1 (Yesway Inc.,
  Nov 23), 424B3 90, EFFECT 28.
- **#64 — 90 observations, all VERIFIED.** BIS: 16 series (14 monthly
  economies + daily US/XM). US policy rate 3.625 (Aug 2026) → 3.875
  (Sep, Oct) — the FOMC 3.75–4.00% midpoint. Euro area 2.25 → 2.50.
  ECB: 12 FX reference rates (USD/EUR 1.0963 / 1.0935 / 1.0975,
  Nov 24–26) + EURIBOR 3M ~2.63%, 1Y ~3.24%.
- **#103 — 358 monthly rows (Jan 1997 – Oct 2026).** Latest Oct 2026:
  margin debit $1,448,360M, free credit cash $210,290M, free credit
  margin $212,890M. Nov 2025 debit was $1,214,321M.
- **#17 — 41,227 Reg SHO rows** (trade date 2026-11-25, 6 venues;
  CNMS 12,376 rows, short share 46.9%; top SOXL 97.3M, FCHL
  73.8M, PLUG 65.8M, NVDA 62.7M; ADF file empty — recorded 0).
  Short interest verified 10/15 (latest settlement 11/13/2026;
  AAPL 143,471,087 shares, 2.80 days to cover). NYSE-listed
  tickers return `data: null` — Nasdaq serves Nasdaq listings only.
- **#16 — STALE: newest week 2023-11-06** (1,000 rows fetched;
  ATS_W_VOL_STATS 1 row, ATS_W_SMBL_FIRM 999 rows in the latest
  week). Real FINRA data of that vintage, never presented as
  current. The `api.finra.org` dataset has not updated since Nov
  2023 as observed from here.
- **#61 — dividends 6/15 verified** (AAPL $0.27 ex 11/12/2026;
  169 upcoming ex-div rows Nov 26–Dec 2); splits calendar 0 rows
  (endpoint intermittent — see per-collector README); buybacks
  12/15 verified (AAPL FY2026 $86,390M; MSFT $22,271M; NVDA
  $40,086M; GOOGL $45,709M FY2025; JPM $31,591M; AVGO $2,450M;
  XOM $15,110M; HPQ $850M; DELL $6,014M; AMBA $1M; META
  $26,248M; AMZN 0 shares FY2025).
- **#65 — holdings 5/5 verified.** SPY 504 holdings / $809.2B
  (repPd 2026-09-30); QQQ 105 / $490.1B (2026-06-30); IVV 508 /
  $888.1B (2026-06-30); VOO 520 / $1,671.2B (2026-06-30, whole
  fund — VOO is a share class); DIA 30 / $45.2B (2026-07-31).
  ICI flows leg BLOCKED (HTTP 403) — holdings are quarterly
  snapshots, NEVER presented as flows.

## Labels

VERIFIED — fetched live, all key fields parsed.
REPORTED — row/filing exists but detail is missing or unparseable
(e.g. an 8-K whose text was not fetched, a Form 4 beyond the parse
cap). The row is real; the gap is recorded, never zero-filled.
UNKNOWN — no data returned (weekend/holiday with no master index, a
watchlist CIK with no filings of that form, a series not published
at the requested frequency).

## Caveats

- The EDGAR master index is posted end-of-day; a same-day run sees
  HTTP 403/404 for today (recorded UNKNOWN, not an error).
- Form 4 / 8-K detail is capped per run (`--max-form4`,
  `--max-items`); unparsed filings are counted, never invented.
- 8-K item extraction searches the full filing text (up to 250k
  chars) because HTML/CSS boilerplate buries the headings.
- The BIS API needs the full dataflow path
  (`/data/dataflow/BIS/WS_CBPOL/1.0/...`) and the SDMX-JSON Accept
  header — the short path returns 500, a plain request 406.
- The ECB's own key policy rates (MRO / deposit facility) have no
  stable SDW key in this API (guessed keys 404) — recorded UNKNOWN;
  EURIBOR is the euro-area rate leg.
- FINRA margin workbook lists newest first; the collector sorts
  ascending before taking the recent window.
- **#17/#16 — Reg SHO is short-sale VOLUME, not short interest;**
  FINRA's `api.finra.org` EquityShortInterest dataset is frozen at
  2018-09-14 and its weeklySummary dataset at 2023-11-06 (both
  verified by offset paging); POST compareFilters always 400.
- **#61 — Nasdaq dividends / short-interest JSON serves
  Nasdaq-listed stocks only;** the splits calendar is unreliable
  from here (served rows twice, then empty on every call since);
  a 10-K carries three years of columns, so the latest period_end
  wins, and inline-XBRL `no` (ixt:fixed-zero) is 0.0.
- **#65 — N-PORT holdings are quarterly, not flows;** ICI is
  403-blocked; the raw N-PORT XML is `primary_doc.xml` at the
  accession root, not the XSL-rendered HTML; SPY's trust CIK is
  884394, DIA's 1041130, VOO is a share class of the Vanguard 500
  Index Fund.
