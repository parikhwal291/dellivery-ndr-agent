"""Exercise polling without external services or real customer information."""

import unittest
from unittest.mock import Mock, patch

import psycopg

from poll_ndrs import NDRPoller, Report, poll_forever
from tms_client import TMSError


def example():
    return {
        "ndr_id": "report-1", "awb": "parcel-1", "brand": "Example",
        "reason_code": "ADDRESS_ISSUE", "attempt_no": 1,
        "attempted_at": "2026-12-23T09:00:00Z",
        "customer": {"name": "Example Person", "phone": "9000000000", "preferred_language": None},
        "address": {"line1": "Example Street"},
    }


class PollTests(unittest.TestCase):
    def setUp(self):
        self.row = example()
        self.poller = NDRPoller("demo")
        client = self.enterContext(patch("poll_ndrs.TMSClient"))
        self.pages = client.return_value.__enter__.return_value.ndr_pages
        self.pages.return_value = [[self.row]]
        self.connect = self.enterContext(patch("poll_ndrs.connect_database"))
        self.load = self.enterContext(patch("poll_ndrs.load_reports", return_value={}))
        self.save = self.enterContext(patch("poll_ndrs.save_reports"))

    def test_account_specific_reference_and_minimum_fields(self):
        report = Report.from_tms(self.row, "demo")
        for private in ("9000000000", "Example Person", "Example Street"):
            self.assertNotIn(private, repr(report))
        self.assertIsNone(report.language)
        self.row["customer"]["phone"] = "+91 90000 00000"
        self.assertEqual(report, Report.from_tms(self.row, "demo"))
        self.assertNotEqual(report.customer_ref, Report.from_tms(self.row, "other").customer_ref)

    def test_multiple_pages_only_write_changed_rows(self):
        second = dict(self.row, ndr_id="report-2", attempt_no=2)
        self.pages.return_value = [[self.row], [second]]
        self.assertEqual(self.poller.scan(), (2, 2))
        self.save.reset_mock()
        second["reason_code"] = "CUSTOMER_REFUSED"
        self.assertEqual(self.poller.scan(), (2, 1))
        self.save.assert_called_once()
        self.assertEqual(self.save.call_args.args[2], [Report.from_tms(second, "demo")])

    def test_restart_loads_once_then_unchanged_feed_never_connects(self):
        self.load.return_value = {"report-1": Report.from_tms(self.row, "demo")}
        self.assertEqual(self.poller.scan(), (1, 0))
        self.connect.assert_called_once()
        self.connect.reset_mock()
        self.connect.side_effect = AssertionError("Idle scan woke Neon")
        self.assertEqual(self.poller.scan(), (1, 0))
        self.assertEqual(self.poller.scan(), (1, 0))
        self.save.assert_not_called()

    def test_failed_commit_is_retried(self):
        self.save.side_effect = [psycopg.OperationalError(), None]
        with self.assertRaises(psycopg.OperationalError):
            self.poller.scan()
        self.assertIsNone(self.poller.last_success)
        self.assertEqual(self.poller.scan(), (1, 1))
        self.assertEqual(self.save.call_count, 2)

    def test_failed_second_page_preserves_first_commit(self):
        def interrupted():
            yield [self.row]
            raise TMSError("Temporary failure")

        self.pages.return_value = interrupted()
        with self.assertRaises(TMSError):
            self.poller.scan()
        self.pages.return_value = [[self.row], [dict(self.row, ndr_id="report-2")]]
        self.assertEqual(self.poller.scan(), (2, 1))
        self.assertEqual(self.save.call_count, 2)

    @patch("poll_ndrs.configured_api_key", return_value="demo")
    def test_worker_retries_then_waits_twenty_minutes_without_logging_details(self, key):
        stop = Mock()
        stop.is_set.side_effect = lambda: stop.wait.call_count == 2
        self.pages.side_effect = [TMSError("sensitive detail"), [[self.row]]]
        with patch("poll_ndrs.monotonic", return_value=0), self.assertLogs("uvicorn.error", "INFO") as logs:
            poll_forever(stop)
        self.assertEqual([call.args[0] for call in stop.wait.call_args_list], [60, 1200])
        self.assertNotIn("sensitive detail", str(logs.output))
