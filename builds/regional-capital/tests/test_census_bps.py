from pathlib import Path
import unittest

from src.census_bps import build_bps_url, collect_census_bps, parse_bps_county_text

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _bps_row(*, units=("D", "D", "D", "D"), bldgs=("0", "0", "0", "0"), vals=("0", "0", "0", "0")):
    """Build one synthetic 30-field BPS data row for Starr County (48427)."""
    fields = ["202609", "48", "427", "3", "7", "Starr County"]
    for i in range(4):
        fields += [bldgs[i], units[i], vals[i]]
    for _ in range(4):
        fields += ["0", "0", "0"]
    assert len(fields) == 30
    return ",".join(fields)


_BPS_HEADER = (
    "Survey,FIPS,FIPS,Region,Division,County,1-unit,,,2-units,,,3-4 units,,,5+ units,,,1-unit rep,,,2-units rep,,,3-4 units rep,,,5+ units rep,,\n"
    "Date,State,County,Code,Code,Name,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value,Bldgs,Units,Value\n"
    "\n"
)


class TestCensusBps(unittest.TestCase):
    def test_url_patterns(self):
        self.assertEqual(build_bps_url(year=2026, month=9, mode="current"), "https://www2.census.gov/econ/bps/County/co2609c.txt")
        self.assertEqual(build_bps_url(year=2026, month=9, mode="ytd"), "https://www2.census.gov/econ/bps/County/co2609y.txt")
        self.assertEqual(build_bps_url(year=2025, mode="annual"), "https://www2.census.gov/econ/bps/County/co2025a.txt")

    def test_suppressed_components_stay_null_not_zero(self):
        """QA repro (RESULT-QA-WAVE10-20261127-CODEX): suppressed 'D' components
        must parse as None and must NOT be coerced to 0 in the totals. Here all
        four estimated-units components are suppressed, so the units total is
        None (blank), not 0. Known-zero buildings/valuation still total 0."""
        recs = parse_bps_county_text(_BPS_HEADER + _bps_row())
        self.assertEqual(len(recs), 1)
        starr = recs[0]
        self.assertIsNone(starr["estimates_with_imputation"]["unit_1"]["units"])
        self.assertIsNone(starr["totals_estimated"]["units"])
        self.assertEqual(starr["totals_estimated"]["buildings"], 0)
        self.assertEqual(starr["totals_estimated"]["valuation_raw"], 0)
        self.assertTrue(starr["totals_estimated"]["partial"])
        self.assertEqual(
            starr["totals_estimated"]["unknown_components"],
            ["unit_1", "unit_2", "unit_3_4", "unit_5_plus"],
        )

    def test_mixed_known_unknown_total_is_blank_with_partial_sum(self):
        """Strict rule (QA): a total is blank when ANY component is unknown.
        The sum of the known components is kept separately as a partial sum."""
        recs = parse_bps_county_text(
            _BPS_HEADER
            + _bps_row(
                units=("D", "2", "0", "5"),
                bldgs=("1", "1", "0", "1"),
                vals=("100000", "200000", "0", "500000"),
            )
        )
        starr = recs[0]
        self.assertIsNone(starr["estimates_with_imputation"]["unit_1"]["units"])
        self.assertIsNone(starr["totals_estimated"]["units"])
        self.assertEqual(starr["totals_estimated"]["known_partial_sums"]["units"], 7)
        self.assertEqual(starr["totals_estimated"]["buildings"], 3)
        self.assertEqual(starr["totals_estimated"]["valuation_raw"], 800000)
        self.assertIsNone(starr["totals_estimated"]["implied_val_per_unit_raw"])
        self.assertTrue(starr["totals_estimated"]["partial"])
        self.assertEqual(starr["totals_estimated"]["unknown_components"], ["unit_1"])

    def test_parse_fixture_filters_starr_and_rgv(self):
        text = (FIXTURES / "co2609c_sample.txt").read_text(encoding="utf-8")
        recs = parse_bps_county_text(text)
        # Should include Starr (48427) and Hidalgo (48215), exclude LA (06037)
        self.assertEqual([r["fips"] for r in recs], ["48427", "48215"])
        starr = recs[0]
        self.assertEqual(starr["county_name"], "Starr County")
        self.assertEqual(starr["totals_estimated"]["units"], 14)
        self.assertEqual(starr["totals_estimated"]["buildings"], 13)
        self.assertEqual(starr["totals_estimated"]["valuation_raw"], 2400000)
        self.assertEqual(starr["reported_only"]["unit_1"]["units"], 10)

    def test_collect_offline_fixture(self):
        res = collect_census_bps(year=2026, month=9, fixture_path=FIXTURES / "co2609c_sample.txt")
        self.assertEqual(res["provenance"], "REPORTED")
        self.assertEqual(res["record_count"], 2)
        self.assertIsNone(res["error"])

    def test_collect_http_error_explicit(self):
        def failing_fetch(url):
            return {"ok": False, "status": 404, "body": "", "error": "HTTP 404: Not Found", "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = collect_census_bps(year=2026, month=11, mode="current", fetcher=failing_fetch)
        self.assertEqual(res["provenance"], "UNKNOWN")
        self.assertIn("404", res["error"])


if __name__ == "__main__":
    unittest.main()
