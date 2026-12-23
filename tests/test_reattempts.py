"""Simulate the TMS and the interval between saving a request and saving its result."""

from datetime import datetime
import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import psycopg

from reattempts import BookingConflict, Reattempts
from tms_client import IST, TMSClient


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.key = uuid4()
        self.conversation = uuid4()
        self.body = {"date": "2026-12-24", "slot": "evening", "note": "Confirmed"}
        self.shipment = {"awb": "demo", "status": "NDR", "opted_out": False,
                         "next_attempt": None, "timeline": []}
        self.posts = []
        self.enterContext(patch("reattempts.sleep"))
        clock = self.enterContext(patch("tms_client.datetime"))
        clock.now.return_value = datetime(2026, 12, 23, tzinfo=IST)
        self.db = Mock(autocommit=True)
        self.db.info.transaction_status = psycopg.pq.TransactionStatus.IDLE
        self.saved = self.db.execute.return_value.fetchone
        self.saved.return_value = (self.conversation, "demo", self.body, "pending", 0)

    def worker(self, send):
        def transport(request):
            if request.method == "GET":
                return httpx.Response(200, json=self.shipment)
            self.posts.append((request.headers["Idempotency-Key"], json.loads(request.content)))
            return send()

        client = self.enterContext(TMSClient(str(self.key), transport=httpx.MockTransport(transport)))
        worker = Reattempts(self.db, client)
        worker._begin_attempt = Mock()
        worker._finish = lambda key, conversation, status: status
        return worker

    def accept(self):
        self.shipment["next_attempt"] = self.body
        self.shipment["timeline"].append({"event": "REATTEMPT_SCHEDULED"})

    def test_success_with_lost_response_is_read_back_once(self):
        def send():
            self.accept()
            raise httpx.ReadTimeout("response lost")

        self.assertEqual(self.worker(send).resume(self.key), "succeeded")
        self.assertEqual(self.posts, [(str(self.key), self.body)])

    def test_restart_after_remote_commit_does_not_send_another_booking(self):
        def crash():
            self.accept()
            raise SystemExit

        with self.assertRaises(SystemExit):
            self.worker(crash).resume(self.key)
        self.saved.return_value = (self.conversation, "demo", self.body, "pending", 1)
        self.assertEqual(self.worker(crash).resume(self.key), "succeeded")
        self.assertEqual(len(self.posts), 1)

    def test_transient_failure_replays_saved_body_and_key(self):
        def send():
            if len(self.posts) == 1:
                return httpx.Response(500)
            self.accept()
            return httpx.Response(200, json={"ok": True})

        self.assertEqual(self.worker(send).resume(self.key), "succeeded")
        self.assertEqual(self.posts, [(str(self.key), self.body)] * 2)

    def test_attempt_budget_survives_restart(self):
        self.saved.return_value = (self.conversation, "demo", self.body, "pending", 2)
        self.assertEqual(self.worker(lambda: httpx.Response(500)).resume(self.key), "unverified")
        self.assertEqual(len(self.posts), 1)

    def test_success_reply_without_matching_readback_stays_unverified(self):
        worker = self.worker(lambda: httpx.Response(200, json={"ok": True}))
        self.assertEqual(worker.resume(self.key), "unverified")
        self.saved.return_value = (self.conversation, "demo", self.body, "unverified", 1)
        self.assertEqual(worker.resume(self.key), "unverified")
        self.assertEqual(len(self.posts), 1)

    def test_missing_timeline_evidence_needs_verification(self):
        self.shipment["next_attempt"] = self.body
        self.assertEqual(self.worker(self.fail).resume(self.key), "unverified")
        self.assertEqual(self.posts, [])

    def test_no_automatic_write_after_opt_out(self):
        self.shipment["opted_out"] = True
        self.assertEqual(self.worker(self.fail).resume(self.key), "unverified")
        self.assertEqual(self.posts, [])

    def test_explicit_rejection_is_terminal(self):
        worker = self.worker(lambda: httpx.Response(400))
        self.assertEqual(worker.resume(self.key), "rejected")
        self.assertEqual(len(self.posts), 1)

    def test_different_slot_is_never_overwritten(self):
        self.shipment["next_attempt"] = dict(self.body, slot="morning")
        self.assertEqual(self.worker(self.fail).resume(self.key), "unverified")
        self.assertEqual(self.posts, [])

    def test_unconfirmed_version_or_other_account_cannot_resume(self):
        self.saved.return_value = None
        with self.assertRaises(BookingConflict):
            self.worker(self.fail).resume(self.key)
        self.assertEqual(self.posts, [])

    def test_caller_cannot_send_from_an_uncommitted_transaction(self):
        self.db.info.transaction_status = psycopg.pq.TransactionStatus.INTRANS
        with self.assertRaises(RuntimeError):
            self.worker(self.fail).resume(self.key)
        self.assertEqual(self.posts, [])
