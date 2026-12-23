"""Shared test fixture. Only synthetic accounts and a simulated TMS."""
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from conversations import Conversations
from database import connect_database
from opt_out import OptOuts, RetryQueue
from poll_ndrs import Report, save_reports
from tms_client import TMSClient


@unittest.skipUnless(os.getenv("RUN_NEON_TESTS") == "1", "Requires Neon")
class SandboxCase(unittest.TestCase):
    reason = "CUSTOMER_NOT_REACHABLE"
    language = "en"
    report_closed = False

    def setUp(self):
        self.dns = os.getenv("NEON_GOOGLE_DNS") == "1"
        self.db = self.enterContext(connect_database(google_dns=self.dns))
        self.secret = uuid4().hex
        self.transport = httpx.MockTransport(self.respond)
        self.client = self.enterContext(TMSClient(self.secret, transport=self.transport))
        self.account = self.client.account_ref
        self.addCleanup(self.cleanup)
        self.chat = Conversations(self.db, self.account)
        self.queue = RetryQueue(google_dns=self.dns)
        self.service = OptOuts(self.db, self.client, self.secret, self.queue)
        self.posts = []
        self.remote = False
        self.fail = False
        self.lose = False
        self.booked = None
        self.enterContext(patch("opt_out.sleep"))
        self.enterContext(patch("reattempts.sleep"))

    def cleanup(self):
        with self.db.transaction():
            for table in ("messages", "timeline_events", "actions"):
                self.db.execute(f"""DELETE FROM ndr.{table} WHERE conversation_id IN
                    (SELECT id FROM ndr.conversations WHERE account_ref = %s)""", (self.account,))
            for table in ("conversations", "shipments", "opt_outs"):
                self.db.execute(f"DELETE FROM ndr.{table} WHERE account_ref = %s", (self.account,))

    def start(self, label="one", customer="fake", language="en"):
        row = Report(label, label, "Demo", customer, "CUSTOMER_NOT_REACHABLE",
                     1, datetime.now(timezone.utc), language)
        save_reports(self.db, self.account, [row])
        return self.chat.start(label)[0]

    def respond(self, request):
        path = request.url.path
        if path.endswith("/ndr"):
            if self.report_closed:
                return httpx.Response(200, json={"next_page": None, "data": []})
            return httpx.Response(200, json={"next_page": None, "data": [{
                "ndr_id": "demo", "awb": "demo", "brand": "Demo", "attempt_no": 1,
                "customer": {"phone": "9000000000", "preferred_language": self.language},
                "reason_code": self.reason, "attempted_at": "2026-12-23T09:00:00Z"}]})
        if request.method == "GET":
            events = [{"event": "REATTEMPT_SCHEDULED"}] if self.booked else []
            return httpx.Response(200, json={"awb": path.split("/")[-1], "timeline": events,
                "opted_out": self.remote, "next_attempt": self.booked, "status": "NDR"})
        if path.endswith("/reattempt"):
            return self.on_booking(request)
        self.assertTrue(path.endswith("/opt-out"))
        self.assertEqual(request.content, b"{}")
        self.posts.append(request.headers["Idempotency-Key"])
        self.assertTrue(self.db.execute("SELECT 1 FROM ndr.opt_outs WHERE account_ref=%s",
                                        (self.account,)).fetchone())
        if self.fail:
            return httpx.Response(503)
        self.remote = True
        if self.lose:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"ok": True})
