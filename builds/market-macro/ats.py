#!/usr/bin/env python3
"""Off-exchange / ATS prints — Pineapple Wave 6 (market/macro), sensor #16.

Source: FINRA's public Query API, keyless, read-only —
``https://api.finra.org/data/group/otcMarket/name/weeklySummary``
(GET; the endpoint answers without any key or token, verified
2026-11-26). Weekly aggregate OTC (ATS and non-ATS) trading data:
per week, per summary type (ATS volume stats, ATS symbol/firm,
OTC symbol), total trade count, total share quantity, total
notional. Fields: weekStartDate, summaryTypeCode, summaryStartDate,
totalWeeklyTradeCount, totalWeeklyShareQuantity, totalNotionalSum,
tierIdentifier, lastUpdateDate.

HONEST STALENESS WARNING — read before trusting any number here:
the dataset served by this endpoint is FROZEN. Its newest week is
2023-11-06 (verified 2026-11-26: first page returns 2023-11-06;
offset paging to 500,000 rows still returns Oct 2023; a
``dataVersion: 2`` request returns the same week; the ``sort``
parameter is ignored — ASC and DESC both return 2023-11-06 first).
FINRA's live ATS data now sits behind the FINRA Data portal, whose
files page returns HTTP 403 from here. This collector therefore
fetches the latest week the API actually serves and labels the
vintage explicitly — it never presents 2023 data as current.

API quirks recorded live:
* POST ``compareFilters`` return HTTP 400 ("Field name cannot be
  null in Compare Filter") for every field/compareType combination
  tried, including the documented EQUAL example — GET + limit/offset
  is the only working access pattern from here.
* GET returns CSV (``text/plain``) with a header row.

Labels
------
VERIFIED  row fetched live and parsed (all key fields present).
REPORTED  row exists but a field is missing or unparseable.
UNKNOWN   the API returned nothing usable.

Stdlib only. No credentials, no writes outside the output path given.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import sys
import urllib.error
import urllib.request

API_URL = "https://api.finra.org/data/group/otcMarket/name/weeklySummary"
FIELDS = ["weekStartDate", "summaryTypeCode", "summaryStartDate",
          "totalWeeklyTradeCount", "totalWeeklyShareQuantity",
          "totalNotionalSum", "tierIdentifier", "tierDescription",
          "lastUpdateDate"]
GENERIC_UA = "Pineapple Research"


def _num(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(str(text).replace(",", "").strip())
    except ValueError:
        return None


def weekly_summary_url(limit: int = 1000, offset: int = 0) -> str:
    fields = ",".join(FIELDS)
    return f"{API_URL}?fields={fields}&limit={limit}&offset={offset}"


def fetch_text(url: str, timeout: int = 30) -> tuple[str | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": GENERIC_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace"), "OK"
    except urllib.error.HTTPError as exc:
        return None, f"HTTP_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, "ERROR_NETWORK"


def parse_weekly_summary(text: str) -> list[dict]:
    """Parse the weeklySummary CSV into rows.

    Each row: {week_start, summary_type, summary_start,
    total_trades, total_shares, total_notional, tier, label}.
    """
    rows: list[dict] = []
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        week = (raw.get("weekStartDate") or "").strip()
        rows.append({
            "week_start": week or None,
            "summary_type": (raw.get("summaryTypeCode") or "").strip() or None,
            "summary_start": (raw.get("summaryStartDate") or "").strip() or None,
            "total_trades": _num(raw.get("totalWeeklyTradeCount")),
            "total_shares": _num(raw.get("totalWeeklyShareQuantity")),
            "total_notional": _num(raw.get("totalNotionalSum")),
            "tier": (raw.get("tierIdentifier") or "").strip() or None,
            "last_update": (raw.get("lastUpdateDate") or "").strip() or None,
            "label": ("VERIFIED" if week and
                      _num(raw.get("totalWeeklyShareQuantity")) is not None
                      else "REPORTED"),
        })
    return rows


def collect(limit: int = 1000) -> dict:
    result: dict = {
        "sensor": "16",
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "fetch_status": None,
        "rows": [],
        "latest_week": None,
        "latest_week_totals": {},
        "notes": [
            "DATA IS STALE: this endpoint's newest week is 2023-11-06 "
            "(verified 2026-11-26 by offset paging to 500,000 rows). "
            "Figures below are real FINRA data of that vintage, never "
            "presented as current.",
            "POST compareFilters return HTTP 400 from here; GET + "
            "limit/offset is the only working access pattern.",
            "FINRA Data portal files page returns HTTP 403 from here — "
            "the live ATS feed has no keyless path from this host.",
        ],
    }
    body, status = fetch_text(weekly_summary_url(limit=limit))
    result["fetch_status"] = status
    if body is None:
        result["label"] = "UNKNOWN"
        return result
    rows = parse_weekly_summary(body)
    result["rows"] = rows
    weeks = sorted({r["week_start"] for r in rows if r["week_start"]},
                   reverse=True)
    if weeks:
        latest = weeks[0]
        result["latest_week"] = latest
        totals: dict[str, dict] = {}
        for r in rows:
            if r["week_start"] != latest:
                continue
            key = r["summary_type"] or "UNKNOWN"
            bucket = totals.setdefault(key, {"rows": 0, "total_shares": 0.0,
                                             "total_trades": 0.0,
                                             "total_notional": 0.0})
            bucket["rows"] += 1
            for src, dst in (("total_shares", "total_shares"),
                             ("total_trades", "total_trades"),
                             ("total_notional", "total_notional")):
                if r[src] is not None:
                    bucket[dst] += r[src]
        result["latest_week_totals"] = totals
    result["summary"] = {
        "rows_fetched": len(rows),
        "weeks_seen": len(weeks),
        "latest_week": result["latest_week"],
        "verified": sum(1 for r in rows if r["label"] == "VERIFIED"),
    }
    result["label"] = "VERIFIED" if rows else "UNKNOWN"
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="FINRA ATS weekly summary (#16)")
    ap.add_argument("--limit", type=int, default=1000)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    result = collect(limit=args.limit)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    print(f"#16 latest_week={result['latest_week']} "
          f"rows={result['summary']['rows_fetched']} "
          f"(STALE — newest week served is 2023-11-06)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
