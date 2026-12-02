#!/usr/bin/env python3
"""Dividends, splits & buybacks — Pineapple Wave 6 (market/macro), sensor #61.

Three legs, all keyless and read-only:

* **Dividends per ticker** (Nasdaq JSON, browser UA):
  ``https://api.nasdaq.com/api/quote/<SYM>/dividends?assetclass=stocks``
  — ex-date, type, amount, declaration / record / payment dates.
  Live 2026-11-26 (AAPL 84 rows, NVDA 54 rows).
* **Market-wide calendars** (Nasdaq JSON, same host):
  ``/api/calendar/splits?date=YYYY-MM-DD`` and
  ``/api/calendar/dividends?date=YYYY-MM-DD`` — upcoming splits
  (symbol, ratio, effective date) and ex-dividend dates for a
  7-day window starting at the run date.
* **Share repurchases from XBRL** (SEC EDGAR, shared ``edgar.py``
  client): the latest 10-Q and 10-K per roster ticker, parsed for
  ``us-gaap:PaymentsForRepurchaseOfCommonStock`` (cash-flow) and,
  as fallback, ``StockRepurchasedDuringPeriodValue`` /
  ``TreasuryStockAcquired``. Context refs resolve to period end
  dates; the ``scale`` attribute is applied, so values are dollars,
  not the raw scaled figure. Live 2026-11-26 (AAPL FY2026 10-K:
  $86,390M).

NOT covered: the Nasdaq ``/api/quote/<SYM>/splits`` endpoint does
not exist (HTTP 404, verified 2026-11-26), and the dividends JSON
carries no splits even for tickers that split (NVDA 10:1, Jun 2024)
— splits come only from the calendar leg.

Labels
------
VERIFIED  row/filing fetched live and parsed (all key fields present).
REPORTED  row exists but a field is missing or unparseable.
UNKNOWN   a lookup returned nothing (ticker with no dividends, a
          CIK with no 10-Q/10-K) — not a failure.

Stdlib only. No credentials, no writes outside the output path given.
The EDGAR client uses the shared placeholder contact in its
User-Agent; no real email is put in.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import urllib.error
import urllib.request

import edgar

NASDAQ_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

ROSTER = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO",
          "JPM", "XOM", "TSLA", "HPQ", "DELL", "KSS", "FLNC", "AMBA"]

BUYBACK_CONCEPTS = ("PaymentsForRepurchaseOfCommonStock",
                    "StockRepurchasedDuringPeriodValue",
                    "StockRepurchasedDuringPeriodShares",
                    "TreasuryStockAcquired")

_TAG_RE = re.compile(r"<ix:nonFraction\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r'(\w[\w:.-]*)="([^"]*)"')
_CTX_RE = re.compile(
    r"<(?:xbrli:)?context\s+id=\"([^\"]+)\"[^>]*>(.*?)</(?:xbrli:)?context>",
    re.DOTALL | re.IGNORECASE)
_END_RE = re.compile(r"<(?:xbrli:)?endDate>([^<]+)</(?:xbrli:)?endDate>",
                     re.IGNORECASE)
_INSTANT_RE = re.compile(r"<(?:xbrli:)?instant>([^<]+)</(?:xbrli:)?instant>",
                         re.IGNORECASE)


def _num(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(str(text).replace(",", "").replace("$", "").strip())
    except ValueError:
        return None


def fetch_nasdaq_json(url: str, timeout: int = 30) -> tuple[dict | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": NASDAQ_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace")), "OK"
    except urllib.error.HTTPError as exc:
        return None, f"HTTP_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, "ERROR_NETWORK"
    except json.JSONDecodeError:
        return None, "ERROR_BAD_JSON"


def dividends_url(symbol: str) -> str:
    return ("https://api.nasdaq.com/api/quote/"
            f"{symbol.upper()}/dividends?assetclass=stocks")


def calendar_url(kind: str, day: dt.date) -> str:
    return ("https://api.nasdaq.com/api/calendar/"
            f"{kind}?date={day.isoformat()}")


def parse_dividends(data: dict, keep: int = 8) -> list[dict]:
    try:
        rows_in = data["data"]["dividends"]["rows"]
    except (KeyError, TypeError):
        return []
    if not rows_in:
        return []
    rows: list[dict] = []
    for r in rows_in[:keep]:
        amount = _num(r.get("amount"))
        rows.append({
            "ex_date": r.get("exOrEffDate"),
            "type": r.get("type"),
            "amount": amount,
            "declaration_date": r.get("declarationDate"),
            "record_date": r.get("recordDate"),
            "payment_date": r.get("paymentDate"),
            "label": ("VERIFIED" if r.get("exOrEffDate") and amount is not None
                      else "REPORTED"),
        })
    return rows


def parse_calendar(data: dict, kind: str) -> list[dict]:
    try:
        rows_in = data["data"]["calendar"]["rows"]
    except (KeyError, TypeError):
        return []
    if not rows_in:
        return []
    rows: list[dict] = []
    for r in rows_in:
        if kind == "splits":
            rows.append({
                "symbol": r.get("symbol"), "name": r.get("name"),
                "ratio": r.get("ratio"),
                "effective_date": r.get("executionDate"),
                "label": "VERIFIED" if r.get("symbol") else "REPORTED",
            })
        else:
            rows.append({
                "symbol": r.get("symbol"), "name": r.get("companyName"),
                "ex_date": r.get("dividend_Ex_Date"),
                "payment_date": r.get("payment_Date"),
                "record_date": r.get("record_Date"),
                "dividend": _num(r.get("dividend_Rate")),
                "label": "VERIFIED" if r.get("symbol") else "REPORTED",
            })
    return rows


def fetch_ticker_ciks() -> dict[str, str]:
    """SEC's company_tickers.json: {ticker: CIK string}."""
    body, status = edgar.fetch_text(TICKERS_URL)
    if body is None:
        return {}
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return {}
    out: dict[str, str] = {}
    for entry in data.values():
        ticker = (entry.get("ticker") or "").upper()
        cik = entry.get("cik_str")
        if ticker and cik is not None:
            out[ticker] = str(cik)
    return out


def parse_contexts(text: str) -> dict[str, str]:
    """Map XBRL context id -> period end date (or instant date)."""
    contexts: dict[str, str] = {}
    for match in _CTX_RE.finditer(text):
        cid, body = match.group(1), match.group(2)
        end = _END_RE.search(body) or _INSTANT_RE.search(body)
        if end:
            contexts[cid] = end.group(1)
    return contexts


def parse_buybacks(text: str) -> list[dict]:
    """Extract repurchase figures from an inline-XBRL filing.

    Returns [{concept, context, period_end, value_usd, shares, label}].
    The scale attribute is applied; dollar values are dollars.
    Inline XBRL renders a zero as ``no`` (ixt:fixed-zero) — that is
    0.0, not a missing value. Share-count concepts (unitRef shares)
    go in ``shares``, not ``value_usd``.
    """
    contexts = parse_contexts(text)
    out: list[dict] = []
    for tag in _TAG_RE.finditer(text):
        attrs = dict(_ATTR_RE.findall(tag.group(0)))
        name = attrs.get("name", "")
        concept = name.split(":")[-1]
        if concept not in BUYBACK_CONCEPTS:
            continue
        body = text[tag.end():]
        close = re.match(r"\s*([^<]*)</ix:nonFraction>", body, re.IGNORECASE)
        raw = close.group(1) if close else None
        value: float | None = None
        if raw is not None:
            # Inline XBRL bodies carry HTML entities (&#8212; is an
            # em dash = zero in a fixed-zero tag) — decode first.
            raw = html.unescape(raw)
            if raw.strip().lower() in ("no", "nil", "—", "-", "–", "none"):
                value = 0.0
            else:
                value = _num(raw)
        scale = _num(attrs.get("scale"))
        if value is not None and scale is not None:
            value = value * (10 ** int(scale))
        ctx = attrs.get("contextRef")
        is_shares = "share" in (attrs.get("unitRef") or "").lower()
        out.append({
            "concept": concept,
            "context": ctx,
            "period_end": contexts.get(ctx) if ctx else None,
            "value_usd": None if is_shares else value,
            "shares": value if is_shares else None,
            "label": ("VERIFIED" if value is not None else "REPORTED"),
        })
    return out


def latest_filing(submissions: dict, form: str) -> dict | None:
    filings = edgar.recent_filings(submissions, {form}, limit=1)
    return filings[0] if filings else None


def fetch_buyback(symbol: str, cik: str | None) -> dict:
    entry: dict = {"symbol": symbol, "cik": cik, "filings": {}}
    if cik is None:
        entry["label"] = "UNKNOWN"
        entry["note"] = "ticker not in SEC company_tickers.json"
        return entry
    submissions, status = edgar.fetch_submissions(cik)
    entry["submissions_status"] = status
    if submissions is None:
        entry["label"] = "UNKNOWN"
        return entry
    for form in ("10-Q", "10-K"):
        filing = latest_filing(submissions, form)
        if filing is None:
            entry["filings"][form] = {"label": "UNKNOWN"}
            continue
        url = edgar.filing_doc_url(cik, filing["accessionNumber"],
                                   filing["primaryDocument"])
        text, doc_status = edgar.fetch_text(url)
        record: dict = {
            "form": form,
            "filing_date": filing["filingDate"],
            "accession": filing["accessionNumber"],
            "doc_status": doc_status,
        }
        if text is None:
            record["label"] = "UNKNOWN"
        else:
            found = parse_buybacks(text)
            # Pick the most recent period per concept: a 10-K cash-flow
            # statement carries three years of columns, and document
            # order is not guaranteed to be newest-first (GOOGL's
            # first tag was FY2023, not FY2025).
            for concept in BUYBACK_CONCEPTS:
                hits = [h for h in found if h["concept"] == concept]
                if hits:
                    hits.sort(key=lambda h: h["period_end"] or "",
                              reverse=True)
                    record.update(hits[0])
                    break
            else:
                record["label"] = "REPORTED"
                record["note"] = ("no repurchase concept found in filing")
            if "label" not in record:
                record["label"] = record.get("label", "VERIFIED")
        entry["filings"][form] = record
    entry["label"] = ("VERIFIED" if any(
        f.get("value_usd") is not None or f.get("shares") is not None
        for f in entry["filings"].values()) else "REPORTED")
    return entry


def fetch_calendar_with_retry(kind: str, day: dt.date,
                              attempts: int = 3) -> list[dict]:
    """Fetch one Nasdaq calendar day, retrying empty responses —
    the calendar endpoint intermittently returns zero rows on a
    first call and the real rows on a retry (verified 2026-11-26)."""
    import time
    for attempt in range(attempts):
        data, status = fetch_nasdaq_json(calendar_url(kind, day))
        if data is not None:
            rows = parse_calendar(data, kind)
            if rows:
                return rows
        if attempt < attempts - 1:
            time.sleep(3 * (attempt + 1))
    return []


def collect(symbols: list[str] | None = None,
            calendar_days: int = 7,
            start: dt.date | None = None) -> dict:
    symbols = symbols if symbols is not None else ROSTER
    start = start or dt.date.today()
    result: dict = {
        "sensor": "61",
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "dividends": {},
        "splits_calendar": [],
        "dividends_calendar": [],
        "buybacks": {},
        "notes": [
            "Nasdaq /api/quote/<SYM>/splits does not exist (HTTP 404) "
            "and the dividends JSON carries no splits — splits come "
            "only from the calendar leg.",
            "Nasdaq dividends / short-interest JSON serves Nasdaq-listed "
            "stocks only — NYSE-listed roster tickers (JPM, XOM, HPQ, "
            "DELL, KSS) return rows null / N/A header values.",
            "The Nasdaq calendar endpoint intermittently returns zero "
            "rows on a first call; calendar days are retried (3x).",
        ],
    }
    for sym in symbols:
        data, status = fetch_nasdaq_json(dividends_url(sym))
        rows = parse_dividends(data) if data is not None else []
        result["dividends"][sym] = {
            "status": status, "rows": rows,
            "label": "VERIFIED" if rows else
                     ("UNKNOWN" if status == "OK" else "REPORTED"),
        }
    for i in range(calendar_days):
        day = start + dt.timedelta(days=i)
        for kind, key in (("splits", "splits_calendar"),
                          ("dividends", "dividends_calendar")):
            for row in fetch_calendar_with_retry(kind, day):
                row["calendar_date"] = day.isoformat()
                result[key].append(row)
    ciks = fetch_ticker_ciks()
    result["ticker_map_status"] = "OK" if ciks else "ERROR"
    for sym in symbols:
        result["buybacks"][sym] = fetch_buyback(sym, ciks.get(sym))
    result["summary"] = {
        "tickers": len(symbols),
        "dividends_verified": sum(
            1 for v in result["dividends"].values()
            if v["label"] == "VERIFIED"),
        "splits_upcoming": len(result["splits_calendar"]),
        "dividends_upcoming": len(result["dividends_calendar"]),
        "buybacks_verified": sum(
            1 for v in result["buybacks"].values()
            if v.get("label") == "VERIFIED"),
    }
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Dividends, splits & buybacks (#61)")
    ap.add_argument("--symbols", default=",".join(ROSTER))
    ap.add_argument("--calendar-days", type=int, default=7)
    ap.add_argument("--date", default=None,
                    help="calendar start date YYYY-MM-DD (default: today)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    start = dt.date.fromisoformat(args.date) if args.date else None
    result = collect(symbols=symbols, calendar_days=args.calendar_days,
                     start=start)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    s = result["summary"]
    print(f"#61 dividends_verified={s['dividends_verified']}/{s['tickers']} "
          f"splits_upcoming={s['splits_upcoming']} "
          f"dividends_upcoming={s['dividends_upcoming']} "
          f"buybacks_verified={s['buybacks_verified']}/{s['tickers']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
