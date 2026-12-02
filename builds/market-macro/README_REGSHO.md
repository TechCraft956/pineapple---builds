# Short-sale activity — sensor #17 (`regsho.py`)

Wave 6 (2026-11-26).

## Why it exists

Short-sale activity is the catalog's crowding / squeeze-setup gauge.
It has two distinct halves that must never be conflated: short-sale
VOLUME (a daily flow — how much was sold short today) and short
INTEREST (a twice-monthly stock — how much is open). This collector
covers both, from two separate live sources.

## What it does

**Leg 1 — Reg SHO daily short-sale volume (FINRA CDN, keyless).**
One pipe-delimited file per trade date per venue:

```
https://cdn.finra.org/equity/regsho/daily/<PREFIX>shvolYYYYMMDD.txt
```

Prefixes: CNMS (consolidated NMS), FNQC (Nasdaq TRF Chicago),
FNRA (ADF), FNSQ (Nasdaq TRF Carteret), FNYX (NYSE TRF), FORF
(ORF). Columns: `Date|Symbol|ShortVolume|ShortExemptVolume|
TotalVolume|Market`. The collector walks back from the run date
(up to 10 days) to the latest trade date whose CNMS file has rows,
then fetches all six venues and aggregates per venue: row count,
total short volume, total volume, short share, top 10 symbols by
short volume.

**Leg 2 — Short interest per ticker (Nasdaq JSON, keyless).**
`https://api.nasdaq.com/api/quote/<SYM>/short-interest?assetclass=stocks`
— the twice-monthly FINRA settlement series: settlement date,
short interest (shares), average daily volume, days to cover.
Roster: 15 tickers (10 mega-caps + 5 recent Lab names).

## Run

```sh
python3 regsho.py --out evidence/regsho_run_20261126.json
python3 regsho.py --date 2026-11-25 --symbols AAPL,NVDA --out evidence/regsho_run_20261126.json
```

## Live evidence (2026-11-26)

- **Trade date 2026-11-25, 41,227 Reg SHO rows** across 6 venues.
  CNMS: 12,376 rows, short share 46.9%. Top by short volume:
  SOXL 97.3M, FCHL 73.8M, PLUG 65.8M, NVDA 62.7M, SPDN 58.7M.
  The ADF (FNRA) file for the date contains no data rows (header
  + a bare `0` line) — recorded as zero rows, never invented.
- **Short interest verified for 10/15 tickers**, latest settlement
  11/13/2026. AAPL: 143,471,087 shares, 2.80 days to cover.
  JPM, XOM, HPQ, DELL, KSS return `data: null` — see caveats.

## Caveats

- **Nasdaq serves short interest for Nasdaq-listed stocks only.**
  NYSE-listed tickers return `data: null` with the message "Short
  interest is only supported for Nasdaq Listed stocks" — recorded
  UNKNOWN with that note, not a fetch failure.
- **FINRA's `api.finra.org` EquityShortInterest dataset is FROZEN:**
  newest settlement date 2018-09-14 (verified 2026-11-26 by offset
  paging 0 / 10,000 / 100,000). The current consolidated short
  interest needs a free FINRA developer account + OAuth (owner step).
- Reg SHO files are posted the evening of the trade date; a
  same-day run walks back to the previous trade date. Weekends and
  holidays have no file (403/404).
- Short volume is a flow and cannot be summed over days to get
  short interest.
