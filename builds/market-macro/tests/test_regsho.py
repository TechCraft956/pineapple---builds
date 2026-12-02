"""Tests for regsho.py (sensor #17, Wave 6).
Stdlib unittest only, no network (live fetches are faked).

Run:  python3 -m unittest discover -s tests -v
from builds/market-macro/
"""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import regsho  # noqa: E402

CNMS_SAMPLE = """Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market
20261125|A|515153.884785|3797|1061246.031589|B,Q,N
20261125|AA|786631.454329|1157|1536531.719818|B,Q,N
20261125|BADLINE
20261125|AAAA|4529|0|3530322.270987|Q
"""

FNRA_EMPTY = """Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market
0
"""

NASDAQ_SI_SAMPLE = {
    "data": {"symbol": "aapl", "shortInterestTable": {
        "headers": {"settlementDate": "Settlement Date"},
        "rows": [
            {"settlementDate": "11/13/2026", "interest": "143,471,087",
             "avgDailyShareVolume": "51,185,713", "daysToCover": 2.802952},
            {"settlementDate": "10/30/2026", "interest": "144,791,472",
             "avgDailyShareVolume": "43,085,075", "daysToCover": 3.360595},
        ]}},
}


class TestUrls(unittest.TestCase):
    def test_regsho_url(self):
        self.assertEqual(
            regsho.regsho_url("CNMS", dt.date(2026, 11, 25)),
            "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20261125.txt")
        self.assertEqual(
            regsho.nasdaq_short_interest_url("aapl"),
            "https://api.nasdaq.com/api/quote/AAPL/short-interest"
            "?assetclass=stocks")


class TestParseRegsho(unittest.TestCase):
    def test_rows(self):
        rows, stats = regsho.parse_regsho(CNMS_SAMPLE)
        self.assertEqual(stats["rows"], 3)
        self.assertEqual(stats["malformed"], 1)
        self.assertEqual(stats["file_date"], "20261125")
        self.assertEqual(rows[0]["symbol"], "A")
        self.assertAlmostEqual(rows[0]["short_volume"], 515153.884785)
        self.assertAlmostEqual(rows[0]["short_pct"],
                               515153.884785 / 1061246.031589)
        self.assertEqual(rows[0]["label"], "VERIFIED")

    def test_empty_file(self):
        rows, stats = regsho.parse_regsho(FNRA_EMPTY)
        self.assertEqual(rows, [])
        self.assertEqual(stats["malformed"], 1)

    def test_bad_header(self):
        rows, stats = regsho.parse_regsho("not a header\n20261125|A|1|0|2|Q\n")
        self.assertEqual(stats["malformed"], 1)
        self.assertEqual(len(rows), 1)


class TestParseNasdaqSi(unittest.TestCase):
    def test_rows(self):
        rows, status, note = regsho.parse_nasdaq_short_interest(NASDAQ_SI_SAMPLE)
        self.assertEqual(status, "OK")
        self.assertIsNone(note)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["settlement_date"], "11/13/2026")
        self.assertEqual(rows[0]["short_interest"], 143471087.0)
        self.assertAlmostEqual(rows[0]["days_to_cover"], 2.802952)
        self.assertEqual(rows[0]["label"], "VERIFIED")

    def test_bad_doc(self):
        rows, status, _ = regsho.parse_nasdaq_short_interest({"data": {}})
        self.assertEqual(rows, [])
        self.assertEqual(status, "ERROR_BAD_JSON")

    def test_nyse_listed(self):
        # Nasdaq serves short interest for Nasdaq-listed stocks only.
        rows, status, note = regsho.parse_nasdaq_short_interest(
            {"data": None,
             "message": "Short interest is only supported for "
                        "Nasdaq Listed stocks"})
        self.assertEqual(rows, [])
        self.assertEqual(status, "OK")
        self.assertIn("Nasdaq Listed", note)


class TestCollect(unittest.TestCase):
    def test_collect(self):
        def fake_fetch(url, ua=None, timeout=30):
            if "CNMSshvol20261125" in url:
                return CNMS_SAMPLE, "OK"
            if "shvol20261125" in url:
                return FNRA_EMPTY, "OK"
            if "short-interest" in url:
                import json as _json
                return _json.dumps(NASDAQ_SI_SAMPLE), "OK"
            return None, "HTTP_404"

        with patch.object(regsho, "fetch_text", side_effect=fake_fetch):
            result = regsho.collect(start=dt.date(2026, 11, 25),
                                    days_back=2, symbols=["AAPL"])
        self.assertEqual(result["summary"]["trade_date"], "2026-11-25")
        self.assertEqual(result["summary"]["regsho_rows"], 3)
        self.assertEqual(result["summary"]["regsho_venues_ok"], 6)
        cnms = result["regsho"]["files"]["CNMS"]
        self.assertEqual(len(cnms["top_by_short_volume"]), 3)
        self.assertEqual(cnms["top_by_short_volume"][0]["symbol"], "AA")
        fnra = result["regsho"]["files"]["FNRA"]
        self.assertEqual(fnra["rows"], 0)
        self.assertEqual(fnra["note"], "file contains no data rows")
        si = result["short_interest"]["AAPL"]
        self.assertEqual(si["latest"]["settlement_date"], "11/13/2026")
        self.assertEqual(result["summary"]["short_interest_verified"], 1)

    def test_no_trade_day(self):
        with patch.object(regsho, "fetch_text",
                          return_value=(None, "HTTP_404")):
            result = regsho.collect(start=dt.date(2026, 11, 25),
                                    days_back=1, symbols=[])
        self.assertEqual(result["summary"]["trade_date"], None)
        self.assertEqual(result["regsho"]["label"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
