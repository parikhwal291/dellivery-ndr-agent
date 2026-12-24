import json
import os
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

import httpx

from gemini import Budget, Gemini, configured_model
from privacy import protect
from safety_flow import QUESTIONS, TEXT
from tests.sandbox_case import RouteCase
from tms_client import IST


def prediction(intent, date=None, slot=None):
    return {"intent": intent, "date": date, "slot": slot}


def answer(result):
    return {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": json.dumps(result)}]}]}


class AdapterTests(unittest.TestCase):
    def test_structured_provider_request_keeps_only_reviewed_numbers(self):
        def respond(request):
            payload = json.loads(request.content)
            self.assertEqual(payload["response_format"]["mime_type"], "application/json")
            self.assertTrue(payload["input"].endswith("DAY 26 AT 18:00"))
            return httpx.Response(200, json=answer(prediction("PROPOSE", "2026-12-26", "evening")))
        model = Gemini("fake", transport=httpx.MockTransport(respond))
        result = model.choose("DAY 26 AT 18:00", today=date(2026, 12, 25))
        self.assertEqual(result, prediction("PROPOSE", "2026-12-26", "evening"))

    def test_wrong_date_slot_or_extra_keys_rejected(self):
        for proposal in (prediction("PROPOSE", "2026-12-27", "evening"),
                         prediction("PROPOSE", "2026-12-28", "evening"),
                         prediction("PROPOSE", "2026-12-26", "morning"),
                         dict(prediction("PROPOSE", "2026-12-26", "evening"), action="write")):
            model = Gemini("fake", transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=answer(proposal))))
            self.assertIsNone(model.choose("DAY 26 AT 18:00", today=date(2026, 12, 25)))

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test"}, clear=True):
            self.assertIsNone(configured_model())
            os.environ["GEMINI_ENABLED"] = "1"
            self.assertIsInstance(configured_model(), Gemini)

    def test_provider_only_receives_reviewed_signal(self):
        calls = []
        def respond(request):
            payload = json.loads(request.content)
            self.assertFalse(payload["store"])
            self.assertTrue(payload["input"].endswith("REQUEST ARRIVAL LATER"))
            self.assertLess(len(payload["input"].encode()), 1024)
            calls.append(1)
            return httpx.Response(200, json=answer(prediction("LATER")))

        model = Gemini("fake", transport=httpx.MockTransport(respond))
        for bad in (None, "Nila", "STOP", "street", "next monday 123456", "REQUEST ARRIVAL LATER extra"):
            self.assertIsNone(model.choose(bad))
        for phrase in ("Could you come later?", "देर से आ सकते हैं?", "Late aa sakte ho?",
                       "தாமதமாக வர முடியுமா?"):
            self.assertEqual(model.choose(protect(phrase, awb="demo").model_text), prediction("LATER"))
        self.assertEqual(len(calls), 4)

    def test_invalid_or_unavailable_returns_no_question(self):
        for response in (httpx.Response(500), httpx.Response(200, text="invalid"),
                         httpx.Response(200, json={}), httpx.Response(200, json=answer("rto")),
                         httpx.Response(200, json=answer("LATER")),
                         httpx.Response(200, json=answer("LATER. Free delivery!")),
                         httpx.Response(200, json=answer(["DATE"])), httpx.ReadTimeout("private")):
            def respond(request):
                if isinstance(response, Exception):
                    raise response
                return response
            model = Gemini("fake", transport=httpx.MockTransport(respond))
            self.assertIsNone(model.choose("next monday"))

    def test_429_cooldown(self):
        now = 0
        send = Mock(return_value=httpx.Response(429, headers={"Retry-After": "90"}))
        model = Gemini("fake", transport=httpx.MockTransport(send), budget=Budget(lambda: now))
        for now in (0, 1, 89, 90):
            self.assertIsNone(model.choose("next monday"))
        self.assertEqual(send.call_count, 2)

    def test_minute_and_day_limits(self):
        now = 0
        budget = Budget(lambda: now)
        for i in range(400):
            now = i // 12 * 60
            self.assertTrue(budget.reserve())
            if i == 11:
                self.assertFalse(budget.reserve())
        now = 86399
        self.assertFalse(budget.reserve())
        now = 86400
        self.assertTrue(budget.reserve())


class GeminiRoutes(RouteCase):
    def on_booking(self, request):
        self.posts.append(request.headers["Idempotency-Key"])
        self.booked = json.loads(request.content)
        raise httpx.ReadTimeout("accepted but response lost")

    def test_numeric_suggestion_is_a_proposal_until_customer_confirms(self):
        self.open_chat()
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        self.model.choose.return_value = prediction("PROPOSE", day.isoformat(), "evening")
        self.assertIn(day.strftime("%d/%m/%Y"), self.say(f"Could you come on {day.day} around 6 pm?"))
        self.assertEqual(self.chat.get(self.cid).state, "confirming")
        self.assertFalse(self.posts)
        self.assertIn("scheduled", self.say("sure"))
        self.assertIsNone(self.say("yes"))
        self.assertEqual(len(self.posts), 1)
        self.assertEqual((self.booked["date"], self.booked["slot"]), (day.isoformat(), "evening"))

    def test_invalid_numeric_suggestion_asks_for_the_date_without_booking(self):
        self.open_chat()
        self.model.choose.return_value = prediction("PROPOSE", "2026-12-01", "evening")
        self.assertEqual(self.say("Could you come on 26 around 6 pm?"), QUESTIONS["DATE"]["en"])
        self.assertNotEqual(self.chat.get(self.cid).state, "confirming")
        self.assertFalse(self.posts)

    def setUp(self):
        super().setUp()
        self.model = self.api.app.state.model = Mock()
        self.model.choose.return_value = prediction("LATER")

    def test_question_only_then_handoff(self):
        self.open_chat()
        self.assertEqual(self.say("Could you come later?"), QUESTIONS["LATER"]["en"])
        self.assertEqual(self.chat.get(self.cid).draft, {})
        self.assertEqual(self.say("Could you come later?"), TEXT["handoff"]["en"])
        self.model.choose.assert_called_once_with("REQUEST ARRIVAL LATER")
        self.assertFalse(self.posts)

    def test_private_and_clear_turns_stay_local(self):
        self.open_chat()
        self.say("tomorrow morning")
        self.say("Could you come later Nila?")
        self.assertFalse(self.posts)
        self.say("STOP")
        self.assertIsNone(self.say("Could you come later?"))
        self.model.choose.assert_not_called()

    def test_address_context_stays_local(self):
        self.reason = "ADDRESS_ISSUE"
        self.open_chat()
        self.say("Could you come later?")
        self.model.choose.assert_not_called()
        self.assertFalse(self.posts)

    def test_model_outage_keeps_local_question(self):
        self.model.choose.return_value = None
        self.open_chat()
        self.assertIn("still like", self.say("Could you come later?"))
        self.assertFalse(self.posts)

    def test_stop_during_selection_suppresses_late_answer(self):
        self.open_chat()
        def stop(signal):
            self.service.stop(self.cid)
            return prediction("LATER")
        self.model.choose.side_effect = stop
        self.assertIsNone(self.say("Could you come later?"))
        self.assertEqual(self.chat.history(self.cid)[-1].kind, "stop_ack")
