import json
import os
import unittest
from unittest.mock import Mock, patch

import httpx

from gemini import Budget, Gemini, configured_model
from privacy import protect
from safety_flow import QUESTIONS, TEXT
from tests.sandbox_case import RouteCase


def answer(label):
    return {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": label}]}]}


class AdapterTests(unittest.TestCase):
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
            return httpx.Response(200, json=answer("LATER"))

        model = Gemini("fake", transport=httpx.MockTransport(respond))
        for bad in (None, "Nila", "STOP", "street", "next monday 123456", "REQUEST ARRIVAL LATER extra"):
            self.assertIsNone(model.choose(bad))
        for phrase in ("Could you come later?", "देर से आ सकते हैं?", "Late aa sakte ho?",
                       "தாமதமாக வர முடியுமா?"):
            self.assertEqual(model.choose(protect(phrase, awb="demo").model_text), "LATER")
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
    def setUp(self):
        super().setUp()
        self.model = self.api.app.state.model = Mock()
        self.model.choose.return_value = "LATER"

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
            return "LATER"
        self.model.choose.side_effect = stop
        self.assertIsNone(self.say("Could you come later?"))
        self.assertEqual(self.chat.history(self.cid)[-1].kind, "stop_ack")
