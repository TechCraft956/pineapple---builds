#!/usr/bin/env python3
"""ETF flows & holdings — Pineapple Wave 6 (market/macro), sensor #65.

Two legs, one live and one blocked:

* **Holdings via SEC Form N-PORT (live, keyless).** For each roster
  ETF trust, the submissions JSON is scanned for the newest NPORT-P
  filings; each filing's raw ``primary_doc.xml`` (at the accession
  root — NOT the XSL-rendered HTML under ``xslFormNPORT-P_X01/``)
  is prefix-read (first 8 KB) and matched on series name — with the
  registrant name (``regName``) as fallback, since single-fund
  trusts file with seriesName ``N/A`` (SPY, DIA), and with (R)
  marks / entities normalised out of both sides. Vanguard ETFs are
  share classes of index funds, so VOO matches the ``Vanguard 500
  Index Fund`` series. The matched filing is then parsed in full:
  fund/series name, reporting period, net assets, holding count,
  top 10 holdings by value (name, CUSIP, value USD, % of net
  assets). Live 2026-11-26 (SPDR Series Trust batch filed
  2026-11-25).

  TIMELINESS CAVEAT, stated plainly: N-PORT is QUARTERLY and may be
  filed up to 60 days after quarter-end. These are holdings
  snapshots, NOT flows. Do not present them as flow data.

* **Weekly ETF flows via ICI (BLOCKED).** ``ici.org`` returns HTTP
  403 (bot protection) from here for the ETF statistics pages, even
  with a browser User-Agent (verified 2026-11-26). No keyless weekly
  flow feed exists from this host; the leg is BLOCKED-needs-unblocked-host,
  not faked from holdings.

Labels
------
VERIFIED  row/filing fetched live and parsed (all key fields present).
REPORTED  row exists but a field is missing or unparseable.
UNKNOWN   a lookup returned nothing (no NPORT-P found for a trust
          within the scan cap) — not a failure.

Stdlib only. No credentials, no writes outside the output path given.
The EDGAR client uses the shared placeholder contact in its
User-Agent; no real email is put in.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

import edgar

NPORT_NS = {"n": "http://www.sec.gov/edgar/nport"}
PREFIX_BYTES = 8192
MAX_FILINGS = 500

# (ticker, CIK, series-name substring to match in the NPORT-P header)
# CIKs are the trusts' own CIKs from SEC company_tickers.json —
# SPY is its own trust (884394), NOT the SPDR Series Trust (1064642).
ROSTER = [
    ("SPY", "884394", "SPDR S&P 500 ETF Trust"),
    ("QQQ", "1067839", "Invesco QQQ Trust"),
    ("IVV", "1100663", "iShares Core S&P 500 ETF"),
    ("VOO", "36405", "Vanguard 500 Index Fund"),
    ("DIA", "1041130", "SPDR Dow Jones Industrial Average ETF Trust"),
]

_SERIES_RE = re.compile(r"<seriesName>([^<]+)</seriesName>")
_REG_RE = re.compile(r"<regName>([^<]+)</regName>")


def _normalize(text: str) -> str:
    """Lowercase, unescape &amp;, drop (R) marks and punctuation, and
    collapse whitespace — so 'State Street(R) SPDR(R) S&P(R) 500(R)
    ETF Trust' matches the roster string 'SPDR S&P 500 ETF Trust'."""
    text = (text.replace("&amp;", "&").replace("(R)", "")
            .replace("(r)", "").lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def match_series(prefix_text: str, match: str) -> bool:
    """True if the roster string matches the filing's series or
    registrant name. Single-fund trusts file with seriesName 'N/A',
    so the registrant name (regName, in fundInfo) is the fallback."""
    want = _normalize(match)
    candidates: list[str] = []
    m = _SERIES_RE.search(prefix_text)
    if m:
        candidates.append(m.group(1))
    m = _REG_RE.search(prefix_text)
    if m:
        candidates.append(m.group(1))
    return any(want in _normalize(c) for c in candidates
               if c.strip().upper() != "N/A")


def nport_url(cik: str, accession: str) -> str:
    nodash = accession.replace("-", "")
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{nodash}/primary_doc.xml")


def fetch_prefix(url: str, limit: int = PREFIX_BYTES) -> tuple[bytes | None, str]:
    """Fetch only the first ``limit`` bytes of a URL (enough for the
    NPORT header: seriesName sits ~1.2 KB in)."""
    req = urllib.request.Request(url, headers={"User-Agent": edgar.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read(limit), "OK"
    except Exception as exc:  # HTTPError / URLError / timeout
        code = getattr(exc, "code", None)
        return None, f"HTTP_{code}" if code else f"ERROR_{type(exc).__name__}"


def _text(elem: ET.Element | None) -> str | None:
    if elem is None or elem.text is None:
        return None
    return elem.text.strip() or None


def _num(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(text.replace(",", "").strip())
    except ValueError:
        return None


def parse_nport(xml_text: str) -> dict:
    """Parse a raw NPORT-P XML doc into fund info + holdings."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return {"label": "REPORTED", "note": "NPORT XML did not parse"}
    out: dict = {"label": "VERIFIED"}
    for key, path in (
            ("registrant", ".//n:regName"),
            ("series", ".//n:seriesName"),
            ("series_id", ".//n:seriesId"),
            ("report_period_end", ".//n:repPdEnd"),
            ("report_period_date", ".//n:repPdDate")):
        out[key] = _text(root.find(path, NPORT_NS))
    out["net_assets"] = _num(_text(root.find(".//n:netAssets", NPORT_NS)))
    out["total_assets"] = _num(_text(root.find(".//n:totAssets", NPORT_NS)))
    holdings: list[dict] = []
    for inv in root.findall(".//n:invstOrSec", NPORT_NS):
        val = _num(_text(inv.find("n:valUSD", NPORT_NS)))
        holdings.append({
            "name": _text(inv.find("n:name", NPORT_NS)),
            "cusip": _text(inv.find("n:cusip", NPORT_NS)),
            "value_usd": val,
            "pct_value": _num(_text(inv.find("n:pctVal", NPORT_NS))),
            "asset_cat": _text(inv.find("n:assetCat", NPORT_NS)),
            "label": "VERIFIED" if val is not None else "REPORTED",
        })
    holdings.sort(key=lambda h: h["value_usd"] or 0, reverse=True)
    out["holdings_count"] = len(holdings)
    out["top_holdings"] = holdings[:10]
    if out["series"] is None or out["net_assets"] is None:
        out["label"] = "REPORTED"
    return out


def fetch_etf(ticker: str, cik: str, series_match: str,
              max_filings: int = MAX_FILINGS) -> dict:
    entry: dict = {"ticker": ticker, "cik": cik,
                   "series_match": series_match}
    submissions, status = edgar.fetch_submissions(cik)
    entry["submissions_status"] = status
    if submissions is None:
        entry["label"] = "UNKNOWN"
        return entry
    filings = edgar.recent_filings(submissions, {"NPORT-P"},
                                   limit=max_filings)
    entry["nport_filings_scanned"] = len(filings)
    if not filings:
        entry["label"] = "UNKNOWN"
        entry["note"] = "no NPORT-P filings in recent submissions"
        return entry
    for filing in filings:
        url = nport_url(cik, filing["accessionNumber"])
        prefix, pstatus = fetch_prefix(url)
        if prefix is None:
            continue
        if not match_series(prefix.decode("utf-8", "replace"), series_match):
            continue
        entry["accession"] = filing["accessionNumber"]
        entry["filing_date"] = filing["filingDate"]
        entry["filing_url"] = url
        full, fstatus = edgar.fetch_text(url)
        entry["doc_status"] = fstatus
        if full is None:
            entry["label"] = "UNKNOWN"
            return entry
        parsed = parse_nport(full)
        entry.update(parsed)
        return entry
    entry["label"] = "UNKNOWN"
    entry["note"] = (f"no NPORT-P in the last {len(filings)} filings "
                     f"matched series '{series_match}'")
    return entry


def collect(roster: list | None = None,
            max_filings: int = MAX_FILINGS) -> dict:
    roster = roster if roster is not None else ROSTER
    result: dict = {
        "sensor": "65",
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "etfs": {},
        "notes": [
            "N-PORT holdings are QUARTERLY snapshots (filed up to 60 "
            "days after quarter-end), NOT flows — never presented as flow.",
            "ICI weekly ETF flows leg BLOCKED: ici.org returns HTTP 403 "
            "from here (verified 2026-11-26). No keyless weekly flow "
            "feed exists from this host.",
        ],
    }
    for ticker, cik, series_match in roster:
        result["etfs"][ticker] = fetch_etf(ticker, cik, series_match,
                                           max_filings=max_filings)
    verified = sum(1 for v in result["etfs"].values()
                   if v.get("label") == "VERIFIED")
    result["summary"] = {
        "etfs": len(roster),
        "verified": verified,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ETF N-PORT holdings (#65)")
    ap.add_argument("--max-filings", type=int, default=MAX_FILINGS)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    result = collect(max_filings=args.max_filings)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    s = result["summary"]
    print(f"#65 etfs_verified={s['verified']}/{s['etfs']} "
          f"(holdings only — ICI flows leg BLOCKED)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
