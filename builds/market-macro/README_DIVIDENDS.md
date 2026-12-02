# Dividends, splits & buybacks — sensor #61 (`dividends.py`)

Wave 6 (2026-11-26).

## Why it exists

The catalog's income leg: which names pay, what is coming
ex-dividend, which splits are scheduled, and who is buying back
stock (from the filings themselves, not a headline).

## What it does

Three legs, one collector, roster of 15 tickers:

1. **Dividends per ticker (Nasdaq JSON, keyless).**
   `https://api.nasdaq.com/api/quote/<SYM>/dividends?assetclass=stocks`
   — ex-date, cash amount, declaration date. Latest dividend
   verified per ticker.
2. **Dividends + splits calendars (Nasdaq JSON, keyless).**
   `https://api.nasdaq.com/api/calendar/dividends?date=YYYY-MM-DD`
   and `.../splits?date=YYYY-MM-DD`, next 7 days. Calendar days
   are retried (3x, backoff) — see caveats.
3. **Buybacks from filings (EDGAR inline XBRL, keyless).**
   The collector resolves each ticker to a CIK via
   `https://www.sec.gov/files/company_tickers.json`, pulls the
   submissions JSON, takes the latest 10-K and 10-Q, downloads the
   primary document and parses inline-XBRL `us-gaap:` tags:
   `PaymentsForRepurchaseOfCommonStock`,
   `StockRepurchasedDuringPeriodValue`,
   `StockRepurchasedDuringPeriodShares` (share count — recorded
   separately, never as dollars), `TreasuryStockAcquired`. The
   `scale` attribute is applied; a 10-K carries three years of
   columns, so the latest `period_end` wins (document order is not
   newest-first). Inline XBRL renders a zero as `no`
   (ixt:fixed-zero) — that is 0.0, not a missing value.

## Run

```sh
python3 dividends.py --out evidence/dividends_run_20261126.json
python3 dividends.py --symbols AAPL,MSFT --calendar-days 3 --out evidence/dividends_run_20261126.json
```

## Live evidence (2026-11-26)

- Dividends: **6/15 verified** (Nasdaq-listed payers; AAPL 84
  rows, NVDA 54 rows; latest AAPL $0.27 ex 11/12/2026).
- Dividends calendar: **169 upcoming ex-div rows** (Nov 26–Dec 2).
- Splits calendar: **0 rows** — endpoint unreliable, see caveats.
- Buybacks: **12/15 verified** — AAPL FY2026 $86,390M, MSFT
  $22,271M, NVDA $40,086M, GOOGL $45,709M (FY2025 — the
  newest-period rule corrected an earlier FY2023 column pick),
  JPM $31,591M, AVGO $2,450M, XOM $15,110M (10-Q), HPQ $850M,
  DELL $6,014M, AMBA $1M, META $26,248M (FY2025; Q3 2026 $0 —
  rendered as an em dash in the filing), AMZN 0 shares in FY2025
  (verified via the share-count concept — Amazon reports no
  dollar repurchase concept). TSLA / KSS / FLNC: no repurchase
  concept found in the latest filings (REPORTED, not an error).

## Caveats

- **Nasdaq serves Nasdaq-listed stocks only.** NYSE-listed payers
  (JPM, XOM, HPQ, DELL, KSS) return `rows: null` and header
  values "N/A" on the dividends endpoint — recorded UNKNOWN with
  that note. Non-payers (AMZN, TSLA, FLNC, AMBA) also return
  `rows: null`, which is correct for them.
- **The splits calendar is unreliable from here.** It served real
  rows twice (12/09/2026 reverse splits, incl. Themes leveraged
  ETFs) then returned empty on every call since, including retries
  with different user-agents and after a pause. The collector
  retries empty calendar days (3x, backoff) and records the
  outcome honestly; a 0-splits run means "endpoint returned no
  rows", not "no splits exist". `/api/quote/<SYM>/splits` does not
  exist (HTTP 404), and the dividends JSON carries no splits even
  for NVDA's 10:1 split (Jun 2024).
- Per-day calendar fetch statuses are not recorded in the output
  (a gap — the counts are aggregated).
