"""Exercise both judge routes without sending a request to the hosted TMS."""
from contextlib import nullcontext
from datetime import datetime, timedelta
import json
import os
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from main import app
from tests.sandbox_case import SandboxCase
from tms_client import IST, TMSClient


class BookingRouteTests(SandboxCase):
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
        self.day = datetime.now(IST).date() + timedelta(days=1)
        if self.day.weekday() == 6:
            self.day += timedelta(days=1)
        self.date_text = self.day.strftime("%d/%m/%Y")

    def open_chat(self):
        response = self.api.post(self.path, json={"awb": "demo", "tms_api_key": self.secret})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.cid = result["conversation_id"]
        return result["messages"]

    def say(self, text):
        response = self.api.post(f"{self.path}/{self.cid}/messages", json={"text": text})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.json()), ["messages"])
        replies = response.json()["messages"]
        return replies[0]["text"] if replies else None

    def on_booking(self, request):
        self.assertEqual(request.url.path, "/v1/shipments/demo/reattempt")
        self.attempts.append(request.headers["Idempotency-Key"])
        self.booked = json.loads(request.content)
        raise httpx.ReadTimeout("accepted but response lost")

    def test_unreachable_correction_and_lost_success(self):
        self.assertIn("still like", self.open_chat()[0]["text"])
        self.assertIn("date", self.say("yes"))
        self.assertIn("morning", self.say(self.date_text))
        self.assertIn("morning", self.say("morning"))
        self.assertIn("evening", self.say("actually evening"))
        self.assertEqual(self.attempts, [])
        answer = self.say("yes")
        self.assertIn("scheduled", answer)
        self.assertIn(self.date_text, answer)
        self.assertIn("evening", answer)
        self.assertEqual(self.booked["slot"], "evening")
        self.assertEqual(self.booked["date"], self.day.isoformat())
        self.assertEqual(self.chat.get(self.cid).state, "resolved")
        self.assertEqual(self.chat.history(self.cid)[-1].masked_text, answer)
        self.assertIsNone(self.say("yes"))
        self.assertEqual(len(self.attempts), 1)

    def test_future_delivery_unverified_then_reconnect_to_closed_report(self):
        self.reason = "FUTURE_DELIVERY_REQUESTED"
        self.language = "hi"
        self.assertIn("तारीख", self.open_chat()[0]["text"])
        def fail(request):
            self.attempts.append(request.headers["Idempotency-Key"])
            return httpx.Response(503)
        self.on_booking = fail
        self.assertIn("शाम", self.say(self.date_text + " शाम"))
        self.assertIn("जाँच", self.say("हाँ"))
        self.assertEqual(len(self.attempts), 3)
        self.assertEqual(len(set(self.attempts)), 1)
        self.assertEqual(self.chat.get(self.cid).state, "pending")
        self.assertIn("जाँच", self.say("हाँ"))
        self.booked = {"date": self.day.isoformat(), "slot": "evening"}
        self.report_closed = True
        self.api.app.state.sessions.clear()
        self.assertIn("तय", self.open_chat()[0]["text"])
        self.assertEqual(self.chat.get(self.cid).state, "resolved")
        self.assertEqual(len(self.attempts), 3)

    def test_rejected_slot_does_not_claim_success(self):
        self.language = "ta"
        self.open_chat()
        self.on_booking = lambda _: httpx.Response(400)
        self.say(self.date_text + " காலை")
        self.assertIn("முடியவில்லை", self.say("ஆம்"))
        self.assertEqual(self.chat.get(self.cid).state, "waiting")
        self.assertIsNone(self.booked)

    def test_stop_while_verifying_suppresses_booking_reply(self):
        self.open_chat()
        def interrupt(request):
            self.booked = json.loads(request.content)
            self.service.stop(self.cid)
            return httpx.Response(200, json={})
        self.on_booking = interrupt
        self.assertIn("shaam", self.say(self.date_text + " shaam"))
        self.assertIsNone(self.say("haan"))
        self.assertEqual(self.chat.history(self.cid)[-1].kind, "stop_ack")
        self.assertEqual(self.chat.get(self.cid).state, "closed")
