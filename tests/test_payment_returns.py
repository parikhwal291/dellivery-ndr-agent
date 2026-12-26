"""Payment and return decisions, with a simulated courier behind both judge endpoints."""
import json
from types import SimpleNamespace
import unittest

import httpx

from intents import interpret_reply
from payment_returns import choice_step
from reattempts import PaymentChanges, Returns
from tests.sandbox_case import RouteCase


class ChoiceTests(unittest.TestCase):
    def test_uncertainty_keeps_payment_and_return_proposals(self):
        for request in ("pay online", "return it"):
            with self.subTest(request=request):
                first = self.say(request)
                repeated = self.say("Could you say that again?")
                self.assertEqual(repeated.question, first.question)
                self.assertEqual(repeated.draft, first.draft)
                self.assertEqual(repeated.state, "confirming")
                self.assertIsNone(self.say("ஆமாம்").question)
                self.assertEqual(self.say("இல்லை நன்றி").state, "waiting")
                self.assertIsNotNone(self.say("sure").question)

    def setUp(self):
        self.case = SimpleNamespace(reason_code="COD_NOT_READY", language="en", draft={}, brand="",
                                    state="waiting", agent_can_reply=True)

    def say(self, text):
        step = choice_step(self.case, text, interpret_reply(text))
        self.case.draft, self.case.language, self.case.state = step.draft, step.language, step.state
        return step

    def test_all_four_languages_and_explicit_consent(self):
        for language, payment, refusal, yes in (
            ("en", "Pay online please", "I never ordered this", "Yes"),
            ("hi", "ऑनलाइन भुगतान करना है", "ऑर्डर नहीं किया", "हाँ"),
            ("hinglish", "UPI link bhej do", "Maine order nahi kiya", "Haan"),
            ("ta", "ஆன்லைனில் செலுத்தலாமா?", "ஆர்டர் செய்யவில்லை", "ஆம்"),
        ):
            with self.subTest(language=language):
                pay = self.say(payment)
                self.assertEqual(pay.language, language)
                self.assertTrue(pay.question)
                self.assertEqual(pay.draft["body"], {"mode": "prepaid"})
                self.assertIsNone(self.say(yes).question)
                ret = self.say(refusal)
                self.assertTrue(ret.question)
                self.assertEqual(ret.draft["kind"], "rto")
                self.assertEqual(ret.draft["body"], {"reason": "Customer did not order"})
                self.assertIsNone(self.say(yes).question)

    def test_opening_yes_denial_and_ambiguous_corrections_do_not_authorise(self):
        for reason in ("CUSTOMER_REFUSED", "COD_NOT_READY"):
            self.case.reason_code = reason
            self.assertTrue(self.say("Yes").question)
            for correction in ("No", "don't send it back", "Yes but wait", "I didn't cancel"):
                self.say("return it")
                self.assertEqual(self.say(correction).draft, {})
                self.assertTrue(self.say("yes").question)

    def test_other_flows_and_human_takeover(self):
        self.assertEqual(self.say("online").draft["kind"], "payment-mode")
        self.assertEqual(self.say("already prepaid").state, "handoff")
        for reply in ("I still want it", "Haan chahiye", "मुझे चाहिए", "பார்சல் வேண்டும்"):
            self.assertEqual(interpret_reply(reply).kind, "reattempt")
        for text in ("STOP", "Change address", "tomorrow evening", "refund please"):
            self.assertIsNone(choice_step(self.case, text, interpret_reply(text)))
        self.case.agent_can_reply = False
        self.assertIsNone(choice_step(self.case, "return it", interpret_reply("return it")))

    def test_verify_current_shipment_not_a_success_message_or_old_event(self):
        payment = PaymentChanges(None, SimpleNamespace(account_ref="demo"))
        returns = Returns(None, SimpleNamespace(account_ref="demo"))
        self.assertEqual(payment._check_shipment({"payment_mode": "PREPAID"}, {}), "succeeded")
        self.assertEqual(returns._check_shipment({"status": "RTO"}, {}), "succeeded")
        self.assertNotEqual(payment._check_shipment({"payment_mode": "COD"}, {}), "succeeded")
        self.assertNotEqual(returns._check_shipment({"status": "NDR", "timeline": [
            {"event": "RTO_CONFIRMED"}]}, {}), "succeeded")


class ChoiceRouteTests(RouteCase):
    reason = "COD_NOT_READY"
    mode = "cod"
    status = "NDR"
    failure = None

    def respond(self, request):
        if request.method == "GET":
            result = super().respond(request).json()
            if "timeline" in result:
                result.update(payment_mode=self.mode, status=self.status)
            return httpx.Response(200, json=result)
        path = request.url.path.rsplit("/", 1)[-1]
        self.assertIn(path, ("payment-mode", "rto"))
        self.attempts.append((path, json.loads(request.content), request.headers["Idempotency-Key"]))
        if self.failure:
            return httpx.Response(self.failure)
        if path == "payment-mode":
            self.mode = "prepaid"
        else:
            self.status = "RTO"
            self.report_closed = True
        raise httpx.ReadTimeout("successful response lost")

    def test_payment_lost_response_and_repeated_yes(self):
        self.open_chat()
        self.say("yes")
        self.assertIn("online", self.say("I want to pay online"))
        self.assertEqual(self.attempts, [])
        answer = self.say("yes")
        self.assertIn("payment link", answer)
        self.assertNotIn("you have paid", answer.lower())
        self.assertIsNone(self.say("yes"))
        self.assertEqual(len(self.attempts), 1)
        self.assertEqual(self.attempts[0][:2], ("payment-mode", {"mode": "prepaid"}))
        self.assertEqual(self.chat.get(self.cid).state, "resolved")

    def test_not_ordered_corrected_then_return_confirmed(self):
        self.reason = "CUSTOMER_REFUSED"
        self.open_chat()
        self.say("yes")
        self.say("I never ordered this")
        self.say("do not send it back")
        self.say("yes")
        self.assertEqual(self.attempts, [])
        self.assertIn("return", self.say("Return it please"))
        self.assertIn("return", self.say("yes"))
        self.assertEqual(len(self.attempts), 1)
        self.assertEqual(self.attempts[0][:2], ("rto", {"reason": "Customer declined delivery"}))
        self.assertIsNone(self.say("yes"))

    def test_payment_claim_cancels_previous_proposal(self):
        self.open_chat()
        self.say("send me a UPI link")
        self.assertIn("desk", self.say("I already paid"))
        self.assertEqual(self.chat.get(self.cid).state, "handoff")
        self.assertIsNone(self.say("yes"))
        self.assertEqual(self.attempts, [])

    def test_customer_changes_mind_and_wants_parcel(self):
        self.reason = "CUSTOMER_REFUSED"
        self.open_chat()
        self.say("Cancel it")
        self.assertIn("date", self.say("I still want it"))
        self.assertEqual(self.chat.get(self.cid).draft["kind"], "reattempt")
        self.say("yes")
        self.assertEqual(self.attempts, [])

    def test_change_of_mind_and_unverified_return(self):
        self.failure = 503
        self.open_chat()
        self.say("UPI link bhej do")
        self.assertIn("wapas", self.say("Nahi chahiye"))
        self.assertIn("check", self.say("Haan"))
        self.assertEqual(len(self.attempts), 3)
        self.assertEqual({p for p, _, _ in self.attempts}, {"rto"})
        self.assertEqual(len({key for _, _, key in self.attempts}), 1)
        self.status = "RTO"
        self.report_closed = True
        self.assertIn("wapas", self.open_chat()[0]["text"])
        self.assertEqual(len(self.attempts), 3)

    def test_rejection_never_claims_payment_success(self):
        self.failure = 400
        self.open_chat()
        self.say("pay online")
        self.assertIn("couldn't", self.say("Yes"))
        self.assertEqual(self.chat.get(self.cid).state, "waiting")
        self.assertEqual(self.mode, "cod")
