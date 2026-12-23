"""Offline tests. The transport records requests without reaching the sandbox."""

import unittest
from datetime import datetime
from unittest.mock import patch

import httpx

from tms_client import IST, TMSClient, TMSError, WriteUnverified


def report(number):
    return {"ndr_id": f"N{number}", "awb": f"A{number}"}


def page(*numbers, next_page=None):
    return httpx.Response(200, json={"data": [report(n) for n in numbers], "next_page": next_page})


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.requests = []
        self.responses = []
        self.enterContext(patch("tms_client._budgets", {}))
        self.enterContext(patch("tms_client.monotonic", lambda: self.now))
        self.enterContext(patch("tms_client.sleep", self.advance))
        self.client = self.make_client()

    def advance(self, seconds):
        self.now += seconds

    def make_client(self, key="test-key"):
        def handle(request):
            self.requests.append(request)
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        return self.enterContext(TMSClient(key, transport=httpx.MockTransport(handle)))

    def test_pagination_follows_next_page_and_skips_overlapping_reports(self):
        self.responses = [page(1, 2, next_page=4), page(2, 3)]
        self.assertEqual(list(self.client.ndr_pages()), [[report(1), report(2)], [report(3)]])
        first, second = self.requests
        self.assertEqual(first.headers["Authorization"], "Bearer test-key")
        self.assertEqual(first.url.params["per_page"], "50")
        self.assertEqual(first.url.params["status"], "open")
        self.assertEqual(second.url.params["page"], "4")

    def test_malformed_and_repeating_pages_fail_instead_of_looping(self):
        for response in [page(1, next_page=1), httpx.Response(200, json={"data": []})]:
            self.responses = [response]
            with self.assertRaises(TMSError):
                list(self.client.ndr_pages())

    def test_awb_filter_rejects_unrelated_report(self):
        self.responses = [page(2)]
        with self.assertRaises(TMSError):
            list(self.client.ndr_pages(awb="A1"))
        self.assertEqual(self.requests[0].url.params["awb"], "A1")

    def test_temporary_errors_back_off_and_count_toward_limit(self):
        self.responses = [httpx.Response(500), httpx.ReadTimeout("timeout"), page(1)]
        self.assertEqual(list(self.client.ndr_pages()), [[report(1)]])
        self.assertTrue(3 <= self.now <= 3.5)
        self.responses = [page()] * 8
        for _ in range(8):
            list(self.client.ndr_pages())
        self.assertEqual(self.now, 60)

    def test_limit_is_shared_by_key_and_foreground_can_pass_busy_poller(self):
        same = self.make_client()
        other = self.make_client("different-key")
        self.responses = [page()] * 32
        for _ in range(10):
            list(self.client.ndr_pages())
        for _ in range(20):
            list(same.ndr_pages(awb="A1"))
        list(other.ndr_pages())
        self.assertEqual(self.now, 0)
        list(self.client.ndr_pages(awb="A1"))
        self.assertEqual(self.now, 60)

    def test_retry_after_applies_to_other_clients_even_after_last_retry(self):
        self.responses = [httpx.Response(429, headers={"Retry-After": "7"}) for _ in range(3)]
        with self.assertRaises(TMSError):
            list(self.client.ndr_pages())
        self.assertEqual(self.now, 14)
        self.responses = [page()]
        list(self.make_client().ndr_pages())
        self.assertEqual(self.now, 21)

    def test_input_errors_are_safe_and_are_not_retried(self):
        self.responses = [httpx.Response(400, text="private customer details")]
        with self.assertRaises(TMSError) as caught:
            self.client.shipment("private-awb")
        self.assertEqual(str(caught.exception), "TMS returned HTTP 400.")
        self.assertEqual(len(self.requests), 1)

    def test_pincode_format_and_serviceability(self):
        self.assertFalse(self.client.serviceable("12345"))
        self.assertEqual(self.requests, [])
        self.responses = [
            httpx.Response(200, json={"pincode": "123456", "valid": True, "serviceable": False})
        ]
        self.assertFalse(self.client.serviceable("123456"))

    def test_missing_write_key_fails_before_request(self):
        with self.assertRaises(ValueError):
            self.client.write_action("A1", "opt-out", {}, idempotency_key="")
        self.assertEqual(self.requests, [])

    def test_throttled_write_keeps_key_and_body(self):
        self.responses = [
            httpx.Response(429, headers={"Retry-After": "4"}),
            httpx.Response(200, json={"ok": True}),
        ]
        self.client.write_action("A1", "payment-mode", {"mode": "prepaid"}, idempotency_key="one")
        self.assertEqual(self.now, 4)
        first, second = self.requests
        self.assertEqual(first.method, "POST")
        self.assertEqual(first.url.path, "/v1/shipments/A1/payment-mode")
        self.assertEqual(first.content, second.content)
        self.assertEqual([r.headers["Idempotency-Key"] for r in self.requests], ["one", "one"])

    @patch("tms_client.datetime")
    def test_invalid_dates_and_slots_never_reach_the_tms(self, clock):
        clock.now.return_value = datetime(2026, 12, 25, tzinfo=IST)
        for date, slot in (("24", "morning"), ("27", "evening"), ("29", "morning"), ("26", "night")):
            booking = {"date": f"2026-12-{date}", "slot": slot, "note": "Confirmed"}
            with self.assertRaises(ValueError):
                self.client.write_action("A1", "reattempt", booking, idempotency_key="saved-key")
        self.assertEqual(self.requests, [])

    @patch("tms_client.datetime")
    def test_rate_limit_wait_can_cross_midnight(self, clock):
        clock.now.side_effect = [datetime(2026, 12, 24, 23, 59, 59), datetime(2026, 12, 25)]
        self.responses = [httpx.Response(429, headers={"Retry-After": "2"})]
        booking = {"date": "2026-12-24", "slot": "evening", "note": "Confirmed"}
        with self.assertRaises(ValueError):
            self.client.write_action("A1", "reattempt", booking, idempotency_key="saved-key")
        clock.now.assert_called_with(IST)
        self.assertEqual(len(self.requests), 1)

    @patch("tms_client.datetime")
    def test_ambiguous_booking_does_not_trigger_a_blind_retry(self, clock):
        clock.now.return_value = datetime(2026, 12, 23, tzinfo=IST)
        booking = {"date": "2026-12-24", "slot": "evening", "note": "Confirmed"}
        for response in (httpx.ReadTimeout("lost"), httpx.Response(500), httpx.Response(200, text="")):
            with self.subTest(response=response):
                self.requests.clear()
                self.responses = [response]
                with self.assertRaises(WriteUnverified):
                    self.client.write_action("A1", "reattempt", booking, idempotency_key="saved-key")
                self.assertEqual(len(self.requests), 1)
