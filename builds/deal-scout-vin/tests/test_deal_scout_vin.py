import json
from pathlib import Path
import unittest

from src.vpic_batch import (
    MAX_BATCH_SIZE,
    build_batch_payload,
    decode_vin_batch,
    normalize_vin_inputs,
    parse_vpic_record,
)
from src.nhtsa_complaints import (
    fetch_vehicle_complaints,
    parse_complaint_record,
    sanitize_nhtsa_date,
    summarize_complaints,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class TestVpicBatch(unittest.TestCase):
    def test_normalize_dedupes_and_parses_year(self):
        out = normalize_vin_inputs([
            " 1hgcm82633a004352 ",
            "1HGCM82633A004352",
            "1XKAD49X*6J000001,2006",
            {"vin": "16HGB20203H000001", "model_year": 2003},
        ])
        self.assertEqual(
            out,
            [
                ("1HGCM82633A004352", None),
                ("1XKAD49X*6J000001", 2006),
                ("16HGB20203H000001", 2003),
            ],
        )

    def test_batch_payload_limit_enforced(self):
        too_many = [(f"1HGCM82633A00{i:04d}", None) for i in range(MAX_BATCH_SIZE + 1)]
        with self.assertRaises(ValueError):
            build_batch_payload(too_many)

    def test_parse_fixture_records_and_flags(self):
        raw = json.loads((FIXTURES / "vpic_batch_sample.json").read_text(encoding="utf-8"))
        parsed = [parse_vpic_record(r) for r in raw["Results"]]
        self.assertEqual(len(parsed), 3)
        # Honda Accord
        self.assertEqual(parsed[0]["decode_status"], "OK")
        self.assertIsNone(parsed[0]["trailer_type"])
        self.assertFalse(parsed[0]["flags"]["is_pre_emissions_diesel"])
        # 2006 Kenworth W900 Class 8 diesel w/ check-digit warning
        self.assertEqual(parsed[1]["decode_status"], "CHECK_DIGIT_WARNING")
        self.assertTrue(parsed[1]["flags"]["is_class_8"])
        self.assertTrue(parsed[1]["flags"]["is_pre_emissions_diesel"])
        # Haulmark trailer
        self.assertTrue(parsed[2]["flags"]["is_trailer"])
        self.assertEqual(parsed[2]["trailer_body_type"], "Enclosed")
        self.assertIsNone(parsed[2]["fuel_type_primary"])

    def test_decode_vin_batch_chunking(self):
        calls = []
        sample_body = (FIXTURES / "vpic_batch_sample.json").read_text(encoding="utf-8")

        def fake_fetch(url, **kwargs):
            calls.append(kwargs["data"].decode("utf-8"))
            return {"ok": True, "status": 200, "body": sample_body, "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        vins = [f"1HGCM82633A00{i:04d}" for i in range(55)]
        res = decode_vin_batch(vins, fetcher=fake_fetch, pace_sec=0.0, batch_size=50)
        self.assertEqual(len(calls), 2)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertIsNone(res["error"])

    def test_decode_vin_batch_http_failure_explicit(self):
        def failing_fetch(url, **kwargs):
            return {"ok": False, "status": 503, "body": "", "error": "HTTP 503: Service Unavailable"}

        res = decode_vin_batch(["1HGCM82633A004352"], fetcher=failing_fetch, pace_sec=0.0)
        self.assertEqual(res["provenance"], "UNKNOWN")
        self.assertIn("503", res["error"])


class TestNhtsaComplaints(unittest.TestCase):
    def test_date_sanitizer_strips_sentinels(self):
        self.assertIsNone(sanitize_nhtsa_date("12/31/1969"))
        self.assertIsNone(sanitize_nhtsa_date("06/28/1016"))
        self.assertEqual(sanitize_nhtsa_date("05/10/2025"), "2025-05-10")

    def test_parse_and_summarize_fixture(self):
        raw = json.loads((FIXTURES / "complaints_sample.json").read_text(encoding="utf-8"))
        recs = [parse_complaint_record(r) for r in raw["results"]]
        self.assertIsNone(recs[0]["date_of_incident"])
        self.assertEqual(recs[1]["date_of_incident"], "2025-05-10")
        summary = summarize_complaints(recs)
        self.assertEqual(summary["total_complaints"], 2)
        self.assertEqual(summary["crash_count"], 1)
        self.assertEqual(summary["fire_count"], 1)
        self.assertEqual(summary["total_injuries"], 1)

    def test_fetch_resolves_variants_and_dedupes(self):
        sample_body = (FIXTURES / "complaints_sample.json").read_text(encoding="utf-8")

        def fake_fetch(url, **kwargs):
            if "products/vehicle/models" in url:
                return {
                    "ok": True,
                    "status": 200,
                    "body": json.dumps({"results": [{"model": "F-150 SUPER CREW"}, {"model": "F-150 SUPERCAB"}]}),
                    "retrieved_at_utc": "2026-11-26T20:00:00Z",
                }
            return {"ok": True, "status": 200, "body": sample_body, "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = fetch_vehicle_complaints("FORD", "F-150", 2015, fetcher=fake_fetch)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertEqual(len(res["query"]["resolved_models"]), 2)
        # Deduplicated by odiNumber across both variants
        self.assertEqual(res["record_count"], 2)

    def test_http_400_empty_is_clean(self):
        def empty_400(url, **kwargs):
            return {"ok": True, "status": 400, "body": '{"count":0,"results":[]}', "retrieved_at_utc": "2026-11-26T20:00:00Z"}

        res = fetch_vehicle_complaints("UNKNOWNMAKE", "NONE", 2025, resolve_variants=False, fetcher=empty_400)
        self.assertEqual(res["provenance"], "VERIFIED")
        self.assertEqual(res["record_count"], 0)
        self.assertIsNone(res["error"])


if __name__ == "__main__":
    unittest.main()
