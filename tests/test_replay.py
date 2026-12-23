"""Offline checks for the evaluator, independent of the private zip and Neon."""
import unittest
from unittest.mock import MagicMock, patch

import httpx

from replay import Parcel, expected_change, opening_message, replay, report


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(reason_code="CUSTOMER_NOT_REACHABLE", language="en", city="Example",
                        brand="Example", customer_turns=["private sample", "yes"],
                        gold={"action": "reattempt", "day_offset": 1, "slot": "morning"})

    def test_wrong_day_fails_even_with_correct_slot(self):
        parcel = Parcel(self.row["reason_code"], "en", "Example", "Example")
        parcel.shipment["next_attempt"] = dict(date="2026-12-24", slot="morning")
        self.assertFalse(expected_change(self.row, parcel, "en")[0])
        parcel.shipment["next_attempt"]["date"] = "2026-12-23"
        self.assertTrue(expected_change(self.row, parcel, "en")[0])

    def test_lost_response_then_same_key_changes_shipment_once(self):
        parcel = Parcel(self.row["reason_code"], "en", "Example", "Example")
        request = httpx.Request("POST", "https://example.invalid/v1/shipments/demo/reattempt",
                                headers={"Idempotency-Key": "example"}, json={"slot": "morning"})
        with self.assertRaises(httpx.ReadTimeout):
            parcel.handle(request)
        self.assertEqual(parcel.handle(request).status_code, 200)
        self.assertEqual(len(parcel.shipment["timeline"]), 1)
        self.assertFalse(parcel.read_back)

    def test_early_and_duplicate_changes_fail_even_when_final_fields_match(self):
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = ("resolved", False, True)
        parcel = Parcel(self.row["reason_code"], "en", "Example", "Example")
        replies = iter([opening_message(self.row["reason_code"], "en"), "question", "success"])

        def faulty_route(api, path, payload):
            if "text" in payload:
                with self.assertRaises(httpx.ReadTimeout):
                    parcel.handle(httpx.Request(
                        "POST", "https://example.invalid/v1/shipments/demo/reattempt",
                        headers={"Idempotency-Key": payload["text"]},
                        json=dict(date="2026-12-23", slot="morning")))
            return "demo", next(replies)

        with patch("replay.post", faulty_route), patch("replay.Parcel", return_value=parcel):
            result = replay(None, db, self.row)
        self.assertTrue({"duplicate", "write sequence", "verification"} <= result[0])
        self.assertFalse(result[3])
        summary = report([self.row], [result])
        self.assertIn("0/1 outcome matches", summary)
        self.assertNotIn("private sample", summary)
