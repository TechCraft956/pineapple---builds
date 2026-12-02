import json
from pathlib import Path
import unittest
import urllib.parse

from src.crypto_onchain import (
    collect_crypto_onchain,
    parse_chains_tvl,
    parse_coingecko_prices,
    parse_dex_volumes,
    parse_stablecoins,
)
from src.usgs_minerals import (
    collect_usgs_minerals,
    discover_mcs_csv_files,
    parse_mcs_csv_text,
)
from src.tx_brb_debt import (
    build_soql_where,
    collect_tx_brb_debt,
    parse_issuance_row,
    parse_local_gov_row,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class TestCryptoOnchain(unittest.TestCase):
    def test_parsers_and_depeg_alert(self):
        chains = parse_chains_tvl(json.loads((FIXTURES / "defillama_chains_sample.json").read_text()))
        # Legacy zero-TVL Binance duplicate dropped
        self.assertEqual(chains["active_chain_count"], 2)
        self.assertEqual(chains["top_chains"][0]["name"], "Ethereum")

        stables = parse_stablecoins(json.loads((FIXTURES / "defillama_stablecoins_sample.json").read_text()))
        self.assertEqual(stables["tracked_count"], 2)
        self.assertEqual(len(stables["depeg_alerts"]), 1)
        self.assertEqual(stables["depeg_alerts"][0]["symbol"], "DUSD")

        dexs = parse_dex_volumes(json.loads((FIXTURES / "defillama_dexs_sample.json").read_text()))
        self.assertEqual(dexs["top_dexs"][0]["name"], "Uniswap")

        prices = parse_coingecko_prices(json.loads((FIXTURES / "coingecko_price_sample.json").read_text()))
        self.assertEqual(len(prices), 2)
        self.assertEqual(prices[0]["coin_id"], "bitcoin")

    def test_collect_end_to_end_mocked(self):
        def fake_fetch(url, **kwargs):
            if "v2/chains" in url:
                body = (FIXTURES / "defillama_chains_sample.json").read_text()
            elif "stablecoins" in url:
                body = (FIXTURES / "defillama_stablecoins_sample.json").read_text()
            elif "overview/dexs" in url:
                body = (FIXTURES / "defillama_dexs_sample.json").read_text()
            else:
                body = (FIXTURES / "coingecko_price_sample.json").read_text()
            return {"ok": True, "status": 200, "body": body, "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = collect_crypto_onchain(fetcher=fake_fetch)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertIsNone(res["error"])
        self.assertEqual(res["record_count"], 1)


class TestUsgsMinerals(unittest.TestCase):
    def test_csv_parse_filters_and_preserves_withheld(self):
        text = (FIXTURES / "usgs_mcs_sample.csv").read_text()
        recs = parse_mcs_csv_text(text, commodities=("LITHIUM", "COPPER"))
        self.assertEqual(len(recs), 3)
        us_li = [r for r in recs if r["country"] == "United States"][0]
        # 'W' (withheld) must NOT be zero-filled
        self.assertEqual(us_li["metrics"]["Prod_2024"], "W")
        self.assertEqual(us_li["metrics"]["Reserves"], 1800000.0)

    def test_sciencebase_discovery_and_collect(self):
        csv_text = (FIXTURES / "usgs_mcs_sample.csv").read_text()
        sb_item = {"files": [{"name": "MCS2026_Commodities_Data.csv", "url": "https://example.usgs.gov/mcs.csv"}]}
        self.assertEqual(len(discover_mcs_csv_files(sb_item)), 1)

        def fake_fetch(url, **kwargs):
            if "sciencebase.gov" in url:
                return {"ok": True, "status": 200, "body": json.dumps(sb_item), "retrieved_at_utc": "2026-11-26T20:00:00Z"}
            return {"ok": True, "status": 200, "body": csv_text, "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = collect_usgs_minerals(fetcher=fake_fetch)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertEqual(res["record_count"], 3)


class TestTxBrbDebt(unittest.TestCase):
    def test_soql_where_builder(self):
        where = build_soql_where(["Starr", "O'Donnell"])
        self.assertIn("upper(governmentname) like '%STARR%'", where)
        self.assertIn("O''DONNELL", where)

    def test_collect_tx_brb_mocked(self):
        def fake_fetch(url, **kwargs):
            if "dyv5-3bjd" in url:
                body = (FIXTURES / "tx_brb_local_gov_sample.json").read_text()
            else:
                body = (FIXTURES / "tx_brb_issuance_sample.json").read_text()
            return {"ok": True, "status": 200, "body": body, "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = collect_tx_brb_debt(fetcher=fake_fetch)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertEqual(res["summary"]["local_gov_rows"], 1)
        self.assertEqual(res["summary"]["issuance_rows"], 1)
        self.assertIn("Starr County", res["summary"]["distinct_governments"])
        self.assertIn("Rio Grande City Grulla ISD", res["summary"]["distinct_governments"])

    def test_collect_tx_brb_paginates_past_500(self):
        """QA defect (RESULT-QA-WAVE10-20261127-CODEX): the query was capped at
        500 rows with no pagination. With a 1,200-row filtered set the
        collector must page ($limit/$offset) until complete and record
        total vs fetched counts."""
        total_rows = 1200
        gov_all = [
            {"governmenttype": "County", "governmentname": "Starr County",
             "fiscalyear": "2024", "totalprincipaloutstanding": "1000"}
            for _ in range(total_rows)
        ]
        iss_all = [{"governmenttype": "County", "governmentname": "Starr County",
                    "issuername": "Starr County", "fiscalyear": "2024"}]

        def fake_fetch(url, **kwargs):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "$select" in qs and "count" in qs["$select"][0]:
                total = total_rows if "dyv5-3bjd" in url else len(iss_all)
                return {"ok": True, "status": 200,
                        "body": json.dumps([{"count": str(total)}]),
                        "retrieved_at_utc": "2026-11-26T20:00:00Z"}
            offset = int(qs.get("$offset", ["0"])[0])
            limit = int(qs.get("$limit", ["500"])[0])
            rows = gov_all if "dyv5-3bjd" in url else iss_all
            return {"ok": True, "status": 200,
                    "body": json.dumps(rows[offset:offset + limit]),
                    "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = collect_tx_brb_debt(fetcher=fake_fetch)
        self.assertEqual(res["summary"]["local_gov_total"], 1200)
        self.assertEqual(res["summary"]["local_gov_rows"], 1200)
        self.assertEqual(res["summary"]["local_gov_pages"], 3)
        self.assertEqual(res["summary"]["issuance_total"], 1)
        self.assertEqual(res["summary"]["issuance_rows"], 1)
        self.assertTrue(res["summary"]["complete"])
        self.assertIsNone(res["error"])


if __name__ == "__main__":
    unittest.main()
