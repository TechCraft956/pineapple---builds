"""Tests for dividends.py (sensor #61, Wave 6).
Stdlib unittest only, no network (Nasdaq/EDGAR fetches are faked).

Run:  python3 -m unittest discover -s tests -v
from builds/market-macro/
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dividends  # noqa: E402

DIV_JSON = {
    "data": {"dividends": {"rows": [
        {"exOrEffDate": "11/12/2026", "type": "Cash", "amount": "$0.27",
         "declarationDate": "11/02/2026", "recordDate": "11/12/2026",
         "paymentDate": "11/16/2026", "currency": "USD"},
        {"exOrEffDate": "08/10/2026", "type": "Cash", "amount": "$0.27",
         "declarationDate": "07/30/2026", "recordDate": "08/10/2026",
         "paymentDate": "08/13/2026", "currency": "USD"},
        {"exOrEffDate": None, "type": "Cash", "amount": None,
         "declarationDate": None, "recordDate": None,
         "paymentDate": None, "currency": "USD"},
    ]}},
}

SPLITS_JSON = {
    "data": {"calendar": {"rows": [
        {"symbol": "AAOG", "name": "Themes ETF Trust",
         "ratio": "1 : 50", "executionDate": "12/09/2026"},
    ]}},
}

DIVCAL_JSON = {
    "data": {"calendar": {"rows": [
        {"symbol": "AAON", "companyName": "AAON, Inc. Common Stock",
         "dividend_Ex_Date": "11/25/2026", "payment_Date": "12/17/2026",
         "record_Date": "11/25/2026", "dividend_Rate": 0.1,
         "indicated_Annual_Dividend": 0.4,
         "announcement_Date": "11/09/2026"},
    ]}},
}

XBRL_SNIPPET = """
<xbrli:context id="c-1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-09-28</xbrli:startDate><xbrli:endDate>2026-09-26</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="c-2"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-09-26</xbrli:instant></xbrli:period></xbrli:context>
<ix:nonFraction unitRef="usd" contextRef="c-1" decimals="-6" name="us-gaap:PaymentsForRepurchaseOfCommonStock" format="ixt:num-dot-decimal" scale="6" id="f-334">86,390</ix:nonFraction>
<ix:nonFraction unitRef="usd" contextRef="c-2" decimals="-6" name="us-gaap:TreasuryStockAcquired" scale="6">1,200</ix:nonFraction>
<ix:nonFraction unitRef="usd" contextRef="c-1" name="us-gaap:NetIncomeLoss" scale="6">112,010</ix:nonFraction>
"""

TICKERS_JSON = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"},
}


class TestParseDividends(unittest.TestCase):
    def test_rows(self):
        rows = dividends.parse_dividends(DIV_JSON)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["ex_date"], "11/12/2026")
        self.assertEqual(rows[0]["amount"], 0.27)
        self.assertEqual(rows[0]["label"], "VERIFIED")
        self.assertEqual(rows[2]["label"], "REPORTED")
        self.assertIsNone(rows[2]["amount"])

    def test_bad_doc(self):
        self.assertEqual(dividends.parse_dividends({}), [])


class TestParseCalendar(unittest.TestCase):
    def test_splits(self):
        rows = dividends.parse_calendar(SPLITS_JSON, "splits")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["symbol"], "AAOG")
        self.assertEqual(rows[0]["ratio"], "1 : 50")
        self.assertEqual(rows[0]["effective_date"], "12/09/2026")

    def test_dividends(self):
        rows = dividends.parse_calendar(DIVCAL_JSON, "dividends")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["symbol"], "AAON")
        self.assertEqual(rows[0]["dividend"], 0.1)
        self.assertEqual(rows[0]["ex_date"], "11/25/2026")


class TestXbrl(unittest.TestCase):
    def test_contexts(self):
        ctx = dividends.parse_contexts(XBRL_SNIPPET)
        self.assertEqual(ctx["c-1"], "2026-09-26")
        self.assertEqual(ctx["c-2"], "2026-09-26")

    def test_buybacks(self):
        found = dividends.parse_buybacks(XBRL_SNIPPET)
        self.assertEqual(len(found), 2)
        pay = [f for f in found
               if f["concept"] == "PaymentsForRepurchaseOfCommonStock"][0]
        self.assertEqual(pay["value_usd"], 86390000000.0)
        self.assertEqual(pay["period_end"], "2026-09-26")
        self.assertEqual(pay["label"], "VERIFIED")
        ts = [f for f in found
              if f["concept"] == "TreasuryStockAcquired"][0]
        self.assertEqual(ts["value_usd"], 1200000000.0)

    def test_no_concepts(self):
        self.assertEqual(dividends.parse_buybacks("<html></html>"), [])

    def test_fixed_zero_and_shares(self):
        snippet = """
<xbrli:context id="c-1"><xbrli:period><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
<ix:nonFraction unitRef="usd" contextRef="c-1" name="us-gaap:PaymentsForRepurchaseOfCommonStock" format="ixt:fixed-zero" scale="6">no</ix:nonFraction>
<ix:nonFraction unitRef="shares" contextRef="c-1" name="us-gaap:StockRepurchasedDuringPeriodShares" scale="6">1,200</ix:nonFraction>
"""
        found = dividends.parse_buybacks(snippet)
        self.assertEqual(len(found), 2)
        # ixt:fixed-zero rendered as "no" is a zero, not a missing value
        self.assertEqual(found[0]["value_usd"], 0.0)
        self.assertEqual(found[0]["period_end"], "2026-09-30")
        # Share counts go in "shares", never in value_usd
        self.assertIsNone(found[1]["value_usd"])
        self.assertEqual(found[1]["shares"], 1200000000.0)

    def test_em_dash_entity_is_zero(self):
        # META's 10-Q renders a zero as the &#8212; entity
        snippet = """
<xbrli:context id="c-1"><xbrli:period><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
<ix:nonFraction unitRef="usd" contextRef="c-1" name="us-gaap:PaymentsForRepurchaseOfCommonStock" format="ixt:fixed-zero" scale="6">&#8212;</ix:nonFraction>
"""
        found = dividends.parse_buybacks(snippet)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["value_usd"], 0.0)


class TestTickerMap(unittest.TestCase):
    @patch("dividends.edgar.fetch_text")
    def test_map(self, mock_fetch):
        import json as _json
        mock_fetch.return_value = (_json.dumps(TICKERS_JSON), "OK")
        out = dividends.fetch_ticker_ciks()
        self.assertEqual(out["AAPL"], "320193")
        self.assertEqual(out["MSFT"], "789019")

    @patch("dividends.edgar.fetch_text", return_value=(None, "HTTP_403"))
    def test_map_failure(self, _mock):
        self.assertEqual(dividends.fetch_ticker_ciks(), {})


class TestBuybackFetch(unittest.TestCase):
    @patch("dividends.edgar.fetch_text", return_value=(XBRL_SNIPPET, "OK"))
    @patch("dividends.edgar.fetch_submissions")
    def test_fetch(self, mock_subs, _mock_text):
        mock_subs.return_value = ({
            "filings": {"recent": {
                "form": ["10-K", "10-Q"],
                "filingDate": ["2026-11-03", "2026-08-01"],
                "accessionNumber": ["0000320193-26-000026",
                                    "0000320193-26-000100"],
                "primaryDocument": ["aapl-20260926.htm", "aapl-20260627.htm"],
                "reportDate": ["2026-09-26", "2026-06-27"],
                "primaryDocDescription": ["", ""],
            }}}, "OK")
        entry = dividends.fetch_buyback("AAPL", "320193")
        self.assertEqual(entry["label"], "VERIFIED")
        k = entry["filings"]["10-K"]
        self.assertEqual(k["value_usd"], 86390000000.0)
        self.assertEqual(k["period_end"], "2026-09-26")
        self.assertEqual(k["filing_date"], "2026-11-03")

    def test_newest_period_wins(self):
        # A 10-K carries three years of columns; document order is not
        # guaranteed newest-first, so the latest period_end wins.
        snippet = """
<xbrli:context id="c-old"><xbrli:period><xbrli:endDate>2023-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="c-new"><xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<ix:nonFraction unitRef="usd" contextRef="c-old" name="us-gaap:PaymentsForRepurchaseOfCommonStock" scale="6">61,504</ix:nonFraction>
<ix:nonFraction unitRef="usd" contextRef="c-new" name="us-gaap:PaymentsForRepurchaseOfCommonStock" scale="6">73,200</ix:nonFraction>
"""
        with patch("dividends.edgar.fetch_text",
                   return_value=(snippet, "OK")), \
             patch("dividends.edgar.fetch_submissions") as mock_subs:
            mock_subs.return_value = ({
                "filings": {"recent": {
                    "form": ["10-K"],
                    "filingDate": ["2026-02-01"],
                    "accessionNumber": ["0001652044-26-000001"],
                    "primaryDocument": ["goog-20251231.htm"],
                    "reportDate": ["2025-12-31"],
                    "primaryDocDescription": [""],
                }}}, "OK")
            entry = dividends.fetch_buyback("GOOGL", "1652044")
        k = entry["filings"]["10-K"]
        self.assertEqual(k["period_end"], "2025-12-31")
        self.assertEqual(k["value_usd"], 73200000000.0)


if __name__ == "__main__":
    unittest.main()
