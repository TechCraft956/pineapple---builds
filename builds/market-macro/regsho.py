#!/usr/bin/env python3
"""Short-sale activity — Pineapple Wave 6 (market/macro), sensor #17.

Two live legs, both keyless and read-only:

* **Reg SHO daily short-sale VOLUME files** (FINRA CDN, no key):
  one pipe-delimited file per trade date per venue —
  ``https://cdn.finra.org/equity/regsho/daily/<PREFIX>shvolYYYYMMDD.txt``
  with prefixes CNMS (consolidated NMS), FNQC (Nasdaq TRF Chicago),
  FNRA (ADF), FNSQ (Nasdaq TRF Carteret), FNYX (NYSE TRF), FORF (ORF).
  Columns: ``Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market``.
  This is short-sale VOLUME (a flow), NOT short interest (a stock) —
  the two are never conflated here.

* **Short interest per ticker** (Nasdaq JSON, no key):
  ``https://api.nasdaq.com/api/quote/<SYM>/short-interest?assetclass=stocks``
  returns the twice-monthly FINRA settlement series — settlement date,
  short interest (shares), average daily volume, days to cover.
  Current as of the run (AAPL latest settlement 2026-11-13 at the
  2026-11-26 run).

NOT live (recorded honestly, not built as live):

* FINRA's ``api.finra.org`` EquityShortInterest dataset is FROZEN —
  its newest settlement date is 2018-09-14 (verified 2026-11-26 by
  paging offsets 0 / 10,000 / 100,000; all rows 2018 or earlier).
  The current consolidated short-interest feed needs a free FINRA
  developer account + OAuth, which is an owner step — see
  ``~/workspace/pineapple/PENDING_OWNER_ACTIONS.md``.
* The ADF (FNRA) daily file for some dates contains no data rows
  (header only, plus a bare ``0`` line) — recorded as zero rows with
  a note, never invented.

Labels
------
VERIFIED  row/file fetched live and parsed (all key fields present).
REPORTED  row exists but a field is missing or unparseable.
UNKNOWN   a lookup returned nothing (no file for that date, a ticker
          with no short-interest rows) — not a failure.

Stdlib only. No credentials, no writes outside the output path given.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.request

REGSHO_BASE = "https://cdn.finra.org/equity/regsho/daily/"
REGSHO_PREFIXES = ["CNMS", "FNQC", "FNRA", "FNSQ", "FNYX", "FORF"]
NASDAQ_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GENERIC_UA = "Pineapple Research"

ROSTER = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO",
          "JPM", "XOM", "TSLA", "HPQ", "DELL", "KSS", "FLNC", "AMBA"]


def regsho_url(prefix: str, day: dt.date) -> str:
    return f"{REGSHO_BASE}{prefix}shvol{day.strftime('%Y%m%d')}.txt"


def _num(text: str) -> float | None:
    try:
        return float(text.replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def parse_regsho(text: str) -> tuple[list[dict], dict]:
    """Parse one Reg SHO daily file.

    Returns (rows, stats) where stats counts rows, malformed lines and
    the file's date. Rows: {date, symbol, short_volume,
    short_exempt_volume, total_volume, markets, short_pct, label}.
    """
    rows: list[dict] = []
    malformed = 0
    file_date = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if i == 0:
            if not line.startswith("Date|Symbol|ShortVolume"):
                malformed += 1
            continue
        if not line.strip():
            continue
        parts = line.split("|")
        if len(parts) != 6:
            malformed += 1
            continue
        date, symbol, short_v, exempt_v, total_v, markets = parts
        short = _num(short_v)
        total = _num(total_v)
        exempt = _num(exempt_v)
        if file_date is None:
            file_date = date
        label = ("VERIFIED" if short is not None and total is not None
                 and total > 0 else "REPORTED")
        rows.append({
            "date": date, "symbol": symbol,
            "short_volume": short, "short_exempt_volume": exempt,
            "total_volume": total, "markets": markets,
            "short_pct": (short / total if short is not None
                          and total else None),
            "label": label,
        })
    return rows, {"rows": len(rows), "malformed": malformed,
                  "file_date": file_date}


def fetch_text(url: str, ua: str = GENERIC_UA,
               timeout: int = 30) -> tuple[str | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace"), "OK"
    except urllib.error.HTTPError as exc:
        return None, f"HTTP_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, f"ERROR_{type(exc).__name__}"


def fetch_regsho_day(day: dt.date) -> dict:
    """Fetch all six venue files for one trade date.

    Returns {date, files: {prefix: {status, rows, totals...}}, ...}.
    """
    out = {"date": day.isoformat(), "files": {}, "total_rows": 0}
    for prefix in REGSHO_PREFIXES:
        url = regsho_url(prefix, day)
        body, status = fetch_text(url)
        entry: dict = {"url": url, "status": status}
        if body is None:
            entry.update({"rows": 0, "label": "UNKNOWN"})
            out["files"][prefix] = entry
            continue
        rows, stats = parse_regsho(body)
        verified = [r for r in rows if r["label"] == "VERIFIED"]
        total_short = sum(r["short_volume"] for r in verified
                          if r["short_volume"] is not None)
        total_vol = sum(r["total_volume"] for r in verified
                        if r["total_volume"] is not None)
        top = sorted(verified,
                     key=lambda r: r["short_volume"] or 0,
                     reverse=True)[:10]
        entry.update({
            "rows": len(rows), "malformed": stats["malformed"],
            "total_short_volume": total_short,
            "total_volume": total_vol,
            "short_pct": (total_short / total_vol if total_vol else None),
            "top_by_short_volume": [
                {"symbol": r["symbol"],
                 "short_volume": r["short_volume"],
                 "total_volume": r["total_volume"],
                 "short_pct": r["short_pct"]} for r in top],
            "label": "VERIFIED" if rows else "REPORTED",
            "note": ("file contains no data rows" if not rows else None),
        })
        out["files"][prefix] = entry
        out["total_rows"] += len(rows)
    return out


def find_latest_trade_date(start: dt.date, days_back: int = 10) -> dt.date | None:
    """Walk back from ``start`` to the latest date whose CNMS file
    exists and has rows (skips weekends/holidays, which 403/404)."""
    for i in range(days_back + 1):
        day = start - dt.timedelta(days=i)
        body, status = fetch_text(regsho_url("CNMS", day))
        if body is None:
            continue
        rows, _ = parse_regsho(body)
        if rows:
            return day
    return None


def nasdaq_short_interest_url(symbol: str) -> str:
    return ("https://api.nasdaq.com/api/quote/"
            f"{symbol.upper()}/short-interest?assetclass=stocks")


def parse_nasdaq_short_interest(data: dict) -> tuple[list[dict], str, str | None]:
    """Parse a Nasdaq short-interest JSON doc into rows.

    Returns (rows, status, note). Rows: {settlement_date,
    short_interest, avg_daily_volume, days_to_cover, label}.
    Nasdaq serves this only for Nasdaq-listed stocks — NYSE-listed
    tickers return ``data: null`` with that message, which is a
    venue limitation, not a fetch failure.
    """
    if data.get("data") is None:
        return [], "OK", data.get("message")
    try:
        rows_in = data["data"]["shortInterestTable"]["rows"]
    except (KeyError, TypeError):
        return [], "ERROR_BAD_JSON", None
    rows: list[dict] = []
    for r in rows_in:
        interest = _num(str(r.get("interest", "")))
        adv = _num(str(r.get("avgDailyShareVolume", "")))
        dtc = _num(str(r.get("daysToCover", "")))
        rows.append({
            "settlement_date": r.get("settlementDate"),
            "short_interest": interest,
            "avg_daily_volume": adv,
            "days_to_cover": dtc,
            "label": ("VERIFIED" if r.get("settlementDate") is not None
                      and interest is not None else "REPORTED"),
        })
    return rows, "OK", None


def fetch_short_interest(symbol: str) -> dict:
    url = nasdaq_short_interest_url(symbol)
    body, status = fetch_text(url, ua=NASDAQ_UA)
    entry: dict = {"symbol": symbol, "url": url, "status": status}
    if body is None:
        entry.update({"rows": [], "label": "UNKNOWN"})
        return entry
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        entry.update({"rows": [], "label": "REPORTED",
                      "note": "response is not JSON"})
        return entry
    rows, parse_status, note = parse_nasdaq_short_interest(data)
    entry.update({"rows": rows, "label": "VERIFIED" if rows else "UNKNOWN",
                  "latest": rows[0] if rows else None,
                  "parse_status": parse_status})
    if note:
        entry["note"] = note
    return entry


def collect(start: dt.date | None = None, days_back: int = 10,
            symbols: list[str] | None = None) -> dict:
    start = start or dt.date.today()
    symbols = symbols if symbols is not None else ROSTER
    result: dict = {
        "sensor": "17",
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "regsho": None,
        "short_interest": {},
        "notes": [
            "Reg SHO files are short-sale VOLUME (a flow), not short "
            "interest (a stock) — never conflated.",
            "FINRA api.finra.org EquityShortInterest dataset is FROZEN: "
            "newest settlement date 2018-09-14 (verified 2026-11-26 by "
            "offset paging). Current consolidated short interest needs a "
            "free FINRA developer account + OAuth (owner step).",
            "Nasdaq short interest covers Nasdaq-listed stocks only — "
            "NYSE-listed tickers return data:null with that message "
            "(JPM, XOM, HPQ, DELL, KSS at the 2026-11-26 run).",
        ],
    }
    day = find_latest_trade_date(start, days_back)
    if day is None:
        result["regsho"] = {"date": None, "files": {},
                            "total_rows": 0, "label": "UNKNOWN",
                            "note": "no CNMS file with rows in window"}
    else:
        result["regsho"] = fetch_regsho_day(day)
        result["regsho"]["label"] = ("VERIFIED"
                                     if result["regsho"]["total_rows"] > 0
                                     else "REPORTED")
    for sym in symbols:
        result["short_interest"][sym] = fetch_short_interest(sym)
    verified_si = sum(1 for v in result["short_interest"].values()
                      if v.get("latest"))
    result["summary"] = {
        "trade_date": result["regsho"]["date"] if result["regsho"] else None,
        "regsho_rows": result["regsho"]["total_rows"] if result["regsho"] else 0,
        "regsho_venues_ok": sum(
            1 for f in (result["regsho"] or {}).get("files", {}).values()
            if f.get("status") == "OK"),
        "short_interest_tickers": len(symbols),
        "short_interest_verified": verified_si,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Reg SHO + short interest (#17)")
    ap.add_argument("--date", default=None,
                    help="start date YYYY-MM-DD (default: today)")
    ap.add_argument("--days-back", type=int, default=10)
    ap.add_argument("--symbols", default=",".join(ROSTER))
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    start = (dt.date.fromisoformat(args.date) if args.date else None)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    result = collect(start=start, days_back=args.days_back, symbols=symbols)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    print(f"#17 trade_date={result['summary']['trade_date']} "
          f"regsho_rows={result['summary']['regsho_rows']} "
          f"short_interest_verified="
          f"{result['summary']['short_interest_verified']}"
          f"/{result['summary']['short_interest_tickers']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
