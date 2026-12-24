"""Shared test fixture. Only synthetic accounts and a simulated TMS."""
from contextlib import nullcontext
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

from main import app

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
        # Never load unrelated customer deadlines from Neon during a fictional test.
        self.enterContext(patch("main.OutreachQueue.run"))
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
        self.fail_opt_out = False
        self.lose = False
        self.booked = None
        self.enterContext(patch("opt_out.sleep"))
        self.enterContext(patch("reattempts.sleep"))

    def cleanup(self, account=None):
        account = account or self.account
        try:
            self._remove_records(self.db, account)
        except psycopg.OperationalError:
            # A dropped connection must not leave a fictional case on the desk.
            with connect_database(google_dns=self.dns) as fresh:
                self._remove_records(fresh, account)

    def _remove_records(self, db, account):
        with db.transaction():
            for table in ("messages", "timeline_events", "actions"):
                db.execute(f"""DELETE FROM ndr.{table} WHERE conversation_id IN
                    (SELECT id FROM ndr.conversations WHERE account_ref = %s)""", (account,))
            for table in ("conversations", "shipments", "opt_outs"):
                db.execute(f"DELETE FROM ndr.{table} WHERE account_ref = %s", (account,))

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
        if self.fail_opt_out:
            return httpx.Response(503)
        self.remote = True
        if self.lose:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"ok": True})


class RouteCase(SandboxCase):
    path = "/api/eval/conversations"

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, EVAL_ENABLED="1", POLLING_ENABLED="0"))
        self.enterContext(patch("eval_routes.TMSClient",
                                side_effect=lambda key: TMSClient(key, transport=self.transport)))
        # Sequential requests can reuse this test connection. Each write must still commit.
        self.enterContext(patch("eval_routes.database", side_effect=lambda _: nullcontext(self.db)))
        self.api = self.enterContext(TestClient(app))
        self.attempts = []

    def check_messages(self, response, *, start=False):
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.secret, response.text)
        result = response.json()
        self.assertEqual(set(result), {"conversation_id", "messages"} if start else {"messages"})
        self.assertIsInstance(result["messages"], list)
        for item in result["messages"]:
            self.assertEqual(set(item), {"text"})
            self.assertIsInstance(item["text"], str)
            self.assertTrue(item["text"].strip())
        return result

    def open_chat(self):
        response = self.api.post(self.path, json={"awb": "demo", "tms_api_key": self.secret})
        result = self.check_messages(response, start=True)
        self.cid = result["conversation_id"]
        return result["messages"]

    def say(self, text):
        response = self.api.post(f"{self.path}/{self.cid}/messages", json={"text": text})
        replies = self.check_messages(response)["messages"]
        return replies[0]["text"] if replies else None
