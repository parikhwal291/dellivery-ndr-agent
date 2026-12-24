"""Exercise polling without external services or real customer information."""

import unittest
import os
from datetime import datetime, timezone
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
    @patch("poll_ndrs.configured_api_key", return_value="demo")
    @patch("poll_ndrs.NDRPoller")
    def test_worker_requires_explicit_zoned_start_time(self, worker, key):
        queue = Mock()
        for value in ("", "invalid", "2026-12-23T10:00", "2026-12-23T15:30:00+05:30"):
            with self.subTest(value=value), patch.dict(os.environ, AUTO_OPEN_FROM=value), \
                    patch("poll_ndrs.logger"):
                poll_forever(Mock(), outreach=queue)
                self.assertIs(worker.call_args.kwargs["outreach"], queue)
                expected = datetime(2026, 12, 23, 10, tzinfo=timezone.utc) if "+" in value else None
                self.assertEqual(worker.call_args.kwargs["start_at"], expected)

    def test_auto_open_only_fresh_reports_once_after_commit(self):
        queue = Mock()
        start = datetime(2026, 12, 23, 10, tzinfo=timezone.utc)
        poller = NDRPoller("demo", outreach=queue, start_at=start)
        fresh = dict(self.row, ndr_id="new", awb="parcel-2", attempted_at="2026-12-23T15:31:00+05:30")
        self.pages.return_value = [[self.row], [fresh]]
        with patch("poll_ndrs.Conversations") as chats, patch("poll_ndrs.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 23, 11, tzinfo=timezone.utc)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            chat = chats.return_value
            chat.start.return_value = ("cid", "opening")
            chat.get.return_value.reminder_due_at = start
            poller.scan()
            self.row["attempted_at"] = fresh["attempted_at"]
            poller.scan()
            self.connect.reset_mock()
            poller.scan()
            self.connect.assert_not_called()
            chat.start.assert_called_once()
            self.assertEqual(chat.start.call_args.args[0], "new")
            queue.schedule.assert_called_once_with((poller.account, "cid"), start)

    def test_open_failure_retries_without_orphan_timer(self):
        queue = Mock()
        poller = NDRPoller("demo", outreach=queue, start_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        with patch("poll_ndrs.Conversations") as chats, patch("poll_ndrs.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 23, 11, tzinfo=timezone.utc)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            chat = chats.return_value
            chat.start.side_effect = [psycopg.OperationalError(), ("blocked", None)]
            with self.assertRaises(psycopg.OperationalError):
                poller.scan()
            self.assertEqual(poller.scan(), (1, 1))
            queue.schedule.assert_not_called()

    def test_desk_copy_does_not_print_link_or_pass_it_as_argument(self):
        from open_chat import copy_link
        with patch("open_chat.subprocess.run") as run, patch("builtins.print") as output:
            copy_link("private-url")
            self.assertEqual(run.call_args.kwargs["input"], b"private-url")
            self.assertNotIn("private-url", str(run.call_args.args))
            output.assert_not_called()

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
