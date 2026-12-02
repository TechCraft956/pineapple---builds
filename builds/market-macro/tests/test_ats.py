"""Tests for ats.py (sensor #16, Wave 6).
Stdlib unittest only, no network (the FINRA API fetch is faked).

Run:  python3 -m unittest discover -s tests -v
from builds/market-macro/
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ats  # noqa: E402

CSV_SAMPLE = """issueSymbolIdentifier,issueName,firmCRDNumber,MPID,marketParticipantName,tierIdentifier,tierDescription,summaryStartDate,totalWeeklyTradeCount,totalWeeklyShareQuantity,productTypeCode,summaryTypeCode,weekStartDate,lastUpdateDate,initialPublishedDate,lastReportedDate,totalNotionalSum
,,,,,NMS,Not Applicable,2023-11-06,66391371,6489206414.000000,,ATS_W_VOL_STATS,2023-11-06,2023-12-11,2023-12-11,2023-11-10,347503970963.000000
ABC,Acme Corp,123,ABCD,Acme BD,ATS,ATS Firm,2023-11-06,1200,5000000.000000,,ATS_W_SMBL_FIRM,2023-11-06,2023-12-11,2023-12-11,2023-11-10,25000000.000000
XYZ,Xyz Inc,456,WXYZ,Xyz BD,OTC,OTC,2023-10-30,900,4000000.000000,,OTC_W_SMBL,2023-10-30,2023-11-20,2023-11-20,2023-11-03,18000000.000000
"""


class TestParse(unittest.TestCase):
    def test_rows(self):
        rows = ats.parse_weekly_summary(CSV_SAMPLE)
        self.assertEqual(len(rows), 3)
        agg = rows[0]
        self.assertEqual(agg["week_start"], "2023-11-06")
        self.assertEqual(agg["summary_type"], "ATS_W_VOL_STATS")
        self.assertEqual(agg["total_shares"], 6489206414.0)
        self.assertEqual(agg["total_notional"], 347503970963.0)
        self.assertEqual(agg["label"], "VERIFIED")
        self.assertEqual(rows[2]["week_start"], "2023-10-30")

    def test_empty(self):
        self.assertEqual(ats.parse_weekly_summary(""), [])


class TestCollect(unittest.TestCase):
    @patch.object(ats, "fetch_text", return_value=(CSV_SAMPLE, "OK"))
    def test_collect(self, _mock):
        result = ats.collect()
        self.assertEqual(result["fetch_status"], "OK")
        self.assertEqual(result["latest_week"], "2023-11-06")
        totals = result["latest_week_totals"]
        self.assertEqual(totals["ATS_W_VOL_STATS"]["rows"], 1)
        self.assertEqual(totals["ATS_W_VOL_STATS"]["total_shares"],
                         6489206414.0)
        self.assertEqual(totals["ATS_W_SMBL_FIRM"]["total_shares"], 5000000.0)
        self.assertEqual(result["summary"]["rows_fetched"], 3)
        self.assertEqual(result["summary"]["weeks_seen"], 2)
        # The staleness warning is part of the output, always.
        self.assertTrue(any("STALE" in n for n in result["notes"]))

    @patch.object(ats, "fetch_text", return_value=(None, "HTTP_403"))
    def test_fetch_failure(self, _mock):
        result = ats.collect()
        self.assertEqual(result["fetch_status"], "HTTP_403")
        self.assertEqual(result["label"], "UNKNOWN")
        self.assertEqual(result["latest_week"], None)


if __name__ == "__main__":
    unittest.main()
