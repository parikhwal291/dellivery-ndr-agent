"""Real, isolated Postgres rows with a fake transport. Never use a live TMS credential."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from threading import Barrier
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx

from conversations import Conversations
from database import connect_database
from main import app
from opt_out import ACK, OptOuts, RetryQueue
from poll_ndrs import Report, save_reports
from reattempts import BookingConflict, Reattempts
from tms_client import IST, TMSClient


class QueueTests(unittest.TestCase):
    def test_no_idle_database_checks(self):
        queue = RetryQueue()
        with patch("opt_out.connect_database") as connect:
            queue.schedule("fictional", datetime.now(timezone.utc) + timedelta(hours=1))
            self.assertFalse(queue.run_due())
            connect.assert_not_called()

    def test_disabled_routes(self):
        with patch.dict(os.environ, EVAL_ENABLED="0", POLLING_ENABLED="0"):
            with TestClient(app) as api:
                self.assertEqual(api.post("/api/eval/conversations", json={}).status_code, 404)


@unittest.skipUnless(os.getenv("RUN_NEON_TESTS") == "1", "Requires Neon")
class StopTests(unittest.TestCase):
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
            return httpx.Response(200, json={"next_page": None, "data": [{
                "ndr_id": "demo", "awb": "demo", "brand": "Demo", "attempt_no": 1,
                "customer": {"phone": "9000000000", "preferred_language": "en"},
                "reason_code": "CUSTOMER_NOT_REACHABLE", "attempted_at": "2026-12-23T09:00:00Z"}]})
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

    def test_once_per_customer_across_shipments_and_languages(self):
        for language in ("en", "hi", "hinglish", "ta"):
            self.remote = False
            cid = self.start(language, language, language)
            other = self.start(language + "2", language, language)
            self.db.execute("UPDATE ndr.conversations SET operator_id='desk' WHERE id=%s", (other,))
            self.assertEqual(self.service.stop(cid), ACK[language])
            self.assertIsNone(self.service.stop(other))
            self.assertEqual(len([m for m in self.chat.history(cid) if m.kind == "stop_ack"]), 1)
            self.assertIsNone(self.chat.record_reply(other, masked_text="hi"))
            self.assertFalse(self.chat.record_outreach(other, sender="operator", masked_text="Hi"))
            self.assertFalse(self.chat.record_outreach(cid, sender="agent", masked_text="Reminder"))
            self.assertIsNone(self.chat.get(other).reminder_due_at)
            self.assertIsNone(self.chat.get(cid).handoff_due_at)
        self.assertEqual(len(self.posts), 4)

    def test_lost_success_reads_back_without_duplicate(self):
        self.lose = True
        cid = self.start()
        self.assertTrue(self.service.stop(cid))
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.db.execute("SELECT status FROM ndr.actions WHERE conversation_id=%s",
                                         (cid,)).fetchone()[0], "succeeded")

    def test_two_simultaneous_stops_commit_once(self):
        cid = self.start()
        ready = Barrier(2)

        def send_stop(_):
            with connect_database(google_dns=self.dns) as db:
                ready.wait(timeout=30)
                return OptOuts(db, self.client, self.secret, self.queue).stop(cid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(send_stop, range(2)))
        self.assertEqual(sum(bool(reply) for reply in replies), 1)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(sum(m.kind == "stop_ack" for m in self.chat.history(cid)), 1)

    def test_stop_prevents_rate_limited_booking_replay(self):
        cid = self.start()
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        bookings = Reattempts(self.db, self.client)
        version = bookings.propose(cid, day.isoformat(), "morning")

        def interrupt(request):
            self.assertTrue(self.service.stop(cid))
            return httpx.Response(429, headers={"Retry-After": "0"})

        self.on_booking = Mock(side_effect=interrupt)
        self.assertEqual(bookings.confirm(cid, version), "unverified")
        self.on_booking.assert_called_once()
        self.assertEqual(self.chat.history(cid)[-1].kind, "stop_ack")

    def test_eval_waits_then_restart_retries_without_second_ack(self):
        self.fail = True
        def fake(key):
            return TMSClient(key, transport=self.transport)
        with patch.dict(os.environ, EVAL_ENABLED="1", POLLING_ENABLED="0"), \
                patch("eval_routes.TMSClient", side_effect=fake), patch("opt_out.TMSClient", side_effect=fake):
            with TestClient(app) as api:
                path = "/api/eval/conversations"
                data = {"awb": "demo", "tms_api_key": self.secret}
                start = api.post(path, json=data).json()
                cid = start["conversation_id"]
                url = f"{path}/{cid}/messages"
                private = "Flat 8, Demo Street, 123456"
                api.post(url, json={"text": private})
                self.assertNotIn(private, repr(self.chat.history(cid)))
                self.assertEqual(self.chat.history(cid)[1].masked_text, "[ADDRESS]")
                result = api.post(url, json={"text": "STOP"}).json()
                self.assertEqual(len(result["messages"]), 1)
                self.assertEqual(len(self.posts), 3)
                self.assertEqual(api.post(url, json={"text": "STOP"}).json(), {"messages": []})
                self.assertTrue(self.chat.get(cid).blocked)
            due = self.db.execute("SELECT retry_due_at FROM ndr.actions WHERE conversation_id=%s",
                                  (cid,)).fetchone()[0]
            self.assertGreater(due, datetime.now(timezone.utc))
            self.db.execute("UPDATE ndr.actions SET retry_due_at=now() WHERE conversation_id=%s", (cid,))
            self.fail = False
            with TestClient(app) as api:
                self.assertEqual(api.post(path, json=data).json()["messages"], [])
                self.assertEqual(api.post(url, json={"text": "hello"}).json(), {"messages": []})
            self.assertEqual(len(self.posts), 4)
            self.assertEqual(len(set(self.posts)), 1)

    def test_background_retry_increases_delay_then_sleeps(self):
        cid = self.start()
        self.fail = True
        self.service.stop(cid)
        self.assertFalse(self.queue.run_due())
        self.assertEqual(len(self.posts), 3)

        def fake(key):
            return TMSClient(key, transport=self.transport)

        with patch("opt_out.TMSClient", side_effect=fake), patch("opt_out.now") as clock:
            clock.return_value = datetime.now(timezone.utc) + timedelta(minutes=2)
            self.assertTrue(self.queue.run_due())
            self.assertEqual(len(self.posts), 6)
            self.assertEqual(self.queue.deadlines[self.secret] - clock.return_value, timedelta(minutes=2))
            self.assertFalse(self.queue.run_due())
            clock.return_value += timedelta(minutes=3)
            self.fail = False
            self.assertTrue(self.queue.run_due())
            self.assertEqual(len(self.posts), 7)
            self.assertEqual(len(set(self.posts)), 1)
            self.assertFalse(self.queue.run_due())
        self.assertEqual(sum(m.kind == "stop_ack" for m in self.chat.history(cid)), 1)

    def test_stop_during_lost_booking_only_verifies(self):
        cid = self.start()
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        bookings = Reattempts(self.db, self.client)
        version = bookings.propose(cid, day.isoformat(), "morning")
        def interrupt(request):
            self.booked = {"date": day.isoformat(), "slot": "morning"}
            self.assertTrue(self.service.stop(cid))
            raise httpx.ReadTimeout("lost")
        self.on_booking = Mock(side_effect=interrupt)
        self.assertEqual(bookings.confirm(cid, version), "succeeded")
        self.on_booking.assert_called_once()
        self.assertEqual(self.chat.get(cid).state, "closed")
        self.assertEqual(self.chat.history(cid)[-1].kind, "stop_ack")
        self.assertTrue(self.db.execute("""SELECT 1 FROM ndr.timeline_events
            WHERE conversation_id=%s AND event_code='reattempt_succeeded'""", (cid,)).fetchone())
        with self.assertRaises(BookingConflict):
            bookings.propose(cid, day.isoformat(), "evening")
