# ETF flows & holdings — sensor #65 (`etf_flows.py`)

Wave 6 (2026-11-26).

## Why it exists

The catalog's ETF leg: who owns what inside the big index ETFs,
and whether money is flowing into them.

## What it does — two legs

1. **Holdings via SEC Form N-PORT (EDGAR, keyless).** For each
   roster ETF trust, the submissions JSON is scanned for the newest
   NPORT-P filings; each filing's raw `primary_doc.xml` (at the
   accession root — NOT the XSL-rendered HTML under
   `xslFormNPORT-P_X01/`) is prefix-read (first 8 KB) and matched
   on series name, with the registrant name (`regName`) as
   fallback, since single-fund trusts file with seriesName `N/A`
   (SPY, DIA), and with (R) marks / entities normalised out of
   both sides. Vanguard ETFs are share classes of index funds, so
   VOO matches the `Vanguard 500 Index Fund` series. The matched
   filing is then parsed in full: fund/series name, reporting
   period, net assets, holding count, top 10 holdings by value
   (name, CUSIP, value USD, % of net assets).
2. **Flows via ICI (BLOCKED).** ici.org returns HTTP 403 even with
   a browser user-agent — no keyless weekly flow feed from this
   host. The collector records the ICI leg BLOCKED and does not
   present N-PORT holdings as flows.

## Run

```sh
python3 etf_flows.py --out evidence/etf_flows_run_20261126.json
```

This run is slow (~12 minutes): each trust scans up to 500 recent
NPORT-P filings, fetching each filing's 8 KB prefix. That is the
cost of finding the right series inside a trust's filing pile.

## Live evidence (2026-11-26)

- **SPY** (SPDR Series Trust, batch filed 2026-11-25): 504
  holdings, net assets $809.2B, reporting period 2026-09-30.
  Top: NVDA $67.8B, AAPL $59.6B, MSFT $46.7B.
- **QQQ** (Invesco QQQ Trust, Series 1): 105 holdings, net
  assets $490.1B, reporting period 2026-06-30. Top: NVDA $37.2B,
  AAPL $32.7B, Micron $27.6B.
- **IVV** (iShares Core S&P 500 ETF): 508 holdings, net assets
  $888.1B, reporting period 2026-06-30. Top: NVDA $66.7B, AAPL
  $58.5B, MSFT $38.2B.
- **VOO** (Vanguard 500 Index Fund): 520 holdings, net assets
  $1,671.2B (the whole fund — VOO is a share class of it),
  reporting period 2026-06-30. Top: NVDA $125.6B, AAPL $110.1B,
  MSFT $71.8B.
- **DIA** (SPDR Dow Jones Industrial Average ETF Trust): 30
  holdings, net assets $45.2B, reporting period 2026-07-31. Top:
  Goldman Sachs $5.2B, Caterpillar $4.2B, Microsoft $2.4B.

## Caveats — read before quoting

- **N-PORT is quarterly, not timely.** Holdings are filed up to
  60 days after quarter-end. These are holdings snapshots — they
  are NEVER flows. There is no keyless timely ETF-flow source
  from here (ICI is 403-blocked).
- Reporting periods lag: QQQ/IVV show 2026-06-30 — that is the
  latest NPORT-P the scan found; the Sep-quarter filing was not
  yet in the recent list at run time.
- CIKs: SPY's trust is **884394** (not 1064642, which is SPDR
  Series Trust — a different registrant); DIA's is **1041130**
  (not 1035205). QQQ 1067839 verified live. VOO's trust is
  **36405** (Vanguard Index Funds — verified via EDGAR full-text
  search; the commonly cited 1021882 is a different Vanguard
  trust whose recent NPORT-Ps cover only 17 bond/Russell series
  and no equity index fund at all).
