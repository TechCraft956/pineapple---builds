"""Tests for etf_flows.py (sensor #65, Wave 6).
Stdlib unittest only, no network (EDGAR fetches are faked).

Run:  python3 -m unittest discover -s tests -v
from builds/market-macro/
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import etf_flows  # noqa: E402

NPORT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport">
  <headerData><filerInfo><filer><issuerCredentials>
  <cik>0001064642</cik></issuerCredentials></filer>
  <seriesName>SPDR S&amp;P 500 ETF Trust</seriesName>
  <seriesId>S000002900</seriesId>
  <repPdEnd>2027-06-30</repPdEnd>
  <repPdDate>2026-09-30</repPdDate>
  </filerInfo></headerData>
  <formData><fundInfo>
  <regName>SPDR S&amp;P 500 ETF TRUST</regName>
  <seriesName>SPDR S&amp;P 500 ETF Trust</seriesName>
  <totAssets>752446254.99</totAssets>
  <netAssets>748787181.18</netAssets>
  </fundInfo><invstOrSec>
  <name>Apple Inc</name><lei>N/A</lei><title>Apple Inc</title>
  <cusip>037833100</cusip><balance>1000.00000000</balance><units>NS</units>
  <curCd>USD</curCd><valUSD>250000.00000000</valUSD>
  <pctVal>0.033389000000</pctVal><payoffProfile>Long</payoffProfile>
  <assetCat>EC</assetCat><issuerCat>CORP</issuerCat><invCountry>US</invCountry>
  </invstOrSec><invstOrSec>
  <name>Microsoft Corp</name><cusip>594918104</cusip>
  <balance>500.00000000</balance><units>NS</units><curCd>USD</curCd>
  <valUSD>200000.00000000</valUSD><pctVal>0.026711000000</pctVal>
  <assetCat>EC</assetCat><issuerCat>CORP</issuerCat><invCountry>US</invCountry>
  </invstOrSec><invstOrSec>
  <name>No Value Co</name><cusip>123456789</cusip>
  <balance>10.00000000</balance><units>NS</units><curCd>USD</curCd>
  <valUSD></valUSD><pctVal></pctVal>
  <assetCat>EC</assetCat><issuerCat>CORP</issuerCat><invCountry>US</invCountry>
  </invstOrSec></formData>
</edgarSubmission>
"""

SUBMISSIONS = {
    "filings": {"recent": {
        "form": ["NPORT-P", "NPORT-P", "8-K"],
        "filingDate": ["2026-11-25", "2026-11-25", "2026-11-24"],
        "accessionNumber": ["0001410368-26-124327",
                            "0001410368-26-123779",
                            "0001410368-26-123000"],
        "primaryDocument": ["xslFormNPORT-P_X01/primary_doc.xml",
                            "xslFormNPORT-P_X01/primary_doc.xml",
                            "form8k.htm"],
        "reportDate": ["2026-09-30", "2026-09-30", ""],
        "primaryDocDescription": ["", "", ""],
    }},
}


class TestParseNport(unittest.TestCase):
    def test_full(self):
        out = etf_flows.parse_nport(NPORT_XML)
        self.assertEqual(out["label"], "VERIFIED")
        self.assertEqual(out["series"], "SPDR S&P 500 ETF Trust")
        self.assertEqual(out["report_period_date"], "2026-09-30")
        self.assertEqual(out["net_assets"], 748787181.18)
        self.assertEqual(out["holdings_count"], 3)
        self.assertEqual(out["top_holdings"][0]["name"], "Apple Inc")
        self.assertEqual(out["top_holdings"][0]["value_usd"], 250000.0)
        self.assertEqual(out["top_holdings"][0]["cusip"], "037833100")
        self.assertEqual(out["top_holdings"][2]["label"], "REPORTED")
        self.assertIsNone(out["top_holdings"][2]["value_usd"])

    def test_bad_xml(self):
        out = etf_flows.parse_nport("<not xml")
        self.assertEqual(out["label"], "REPORTED")


class TestUrls(unittest.TestCase):
    def test_nport_url(self):
        self.assertEqual(
            etf_flows.nport_url("1064642", "0001410368-26-124327"),
            "https://www.sec.gov/Archives/edgar/data/1064642/"
            "000141036826124327/primary_doc.xml")


class TestMatchSeries(unittest.TestCase):
    def test_series_match(self):
        self.assertTrue(etf_flows.match_series(
            "<seriesName>iShares Core S&amp;P 500 ETF</seriesName>",
            "iShares Core S&P 500 ETF"))
        self.assertFalse(etf_flows.match_series(
            "<seriesName>iShares Core S&amp;P Mid-Cap ETF</seriesName>",
            "iShares Core S&P 500 ETF"))

    def test_regname_fallback(self):
        # Single-fund trusts file seriesName N/A; the registrant
        # name carries the fund name, with (R) marks.
        prefix = ("<seriesName>N/A</seriesName>"
                  "<regName>State Street(R) SPDR(R) S&amp;P 500(R) "
                  "ETF Trust</regName>")
        self.assertTrue(etf_flows.match_series(
            prefix, "SPDR S&P 500 ETF Trust"))
        self.assertFalse(etf_flows.match_series(
            prefix, "Vanguard S&P 500 ETF"))


class TestFetchEtf(unittest.TestCase):
    @patch("etf_flows.edgar.fetch_text", return_value=(NPORT_XML, "OK"))
    @patch("etf_flows.fetch_prefix")
    @patch("etf_flows.edgar.fetch_submissions",
           return_value=(SUBMISSIONS, "OK"))
    def test_match_first_filing(self, _m_sub, mock_prefix, _m_text):
        mock_prefix.return_value = (
            b'<seriesName>SPDR S&amp;P 500 ETF Trust</seriesName>', "OK")
        entry = etf_flows.fetch_etf("SPY", "1064642",
                                    "SPDR S&P 500 ETF Trust")
        self.assertEqual(entry["label"], "VERIFIED")
        self.assertEqual(entry["accession"], "0001410368-26-124327")
        self.assertEqual(entry["filing_date"], "2026-11-25")
        self.assertEqual(entry["holdings_count"], 3)

    @patch("etf_flows.fetch_prefix")
    @patch("etf_flows.edgar.fetch_submissions",
           return_value=(SUBMISSIONS, "OK"))
    def test_no_match(self, _m_sub, mock_prefix):
        mock_prefix.return_value = (
            b'<seriesName>Some Other Series</seriesName>', "OK")
        entry = etf_flows.fetch_etf("SPY", "1064642",
                                    "SPDR S&P 500 ETF Trust")
        self.assertEqual(entry["label"], "UNKNOWN")
        self.assertIn("no NPORT-P", entry["note"])

    @patch("etf_flows.edgar.fetch_submissions", return_value=(None, "HTTP_403"))
    def test_submissions_fail(self, _mock):
        entry = etf_flows.fetch_etf("SPY", "1064642",
                                    "SPDR S&P 500 ETF Trust")
        self.assertEqual(entry["label"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
