from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from address_flow import address_step, initial_address
from tms_client import TMSError


class AddressTests(unittest.TestCase):
    def test_unclear_repeats_address_but_no_withdraws_permission(self):
        first = self.say("Flat 7, Demo Road, near Tower, 123456")
        repeated = self.say("Could you repeat that?")
        self.assertEqual(repeated.state, "confirming")
        self.assertEqual(repeated.draft, first.draft)
        self.assertEqual(repeated.question, first.question)
        self.assertEqual(self.say("जी नहीं").state, "waiting")
        self.assertIsNotNone(self.say("sure").question)
        self.assertIn("Garden", self.say("Landmark: Garden").question)
        self.assertIsNone(self.say("हाँ ठीक है").question)

    def setUp(self):
        self.case = SimpleNamespace(
            reason_code="ADDRESS_ISSUE", state="waiting", language="en", agent_can_reply=True,
            draft=initial_address({"reason_code": "ADDRESS_ISSUE", "address": {"city": "Demo City"}}),
        )
        self.check = Mock(return_value=True)

    def say(self, text):
        step = address_step(self.case, text, self.check)
        self.case.draft, self.case.state = step.draft, step.state
        return step

    def test_four_languages(self):
        for text, yes, label in (
            ("Full address: Flat 9, Demo Road, near Test Park, 123456", "Yes", "Should"),
            ("Address galat hai. Flat 9, Demo Road, Test Park ke paas, pincode 123456", "Haan", "Kya"),
            ("पता गलत है। Flat 9, Demo Road, Test Park के पास, पिनकोड 123456", "हाँ", "क्या"),
            ("முகவரி தவறு. Flat 9, Demo Road, Test Park அருகில், பின்கோடு 123456", "ஆம்", "இந்த"),
        ):
            with self.subTest(label=label):
                self.case.draft = {"kind": "address", "body": {"city": "Demo City"}}
                self.case.state = "waiting"
                step = self.say(text)
                self.assertIn(label, step.question)
                self.assertNotIn("Demo Road", repr(step))
                self.assertEqual(step.draft["body"], {"line1": "Flat 9, Demo Road", "landmark": "Test Park",
                                                      "city": "Demo City", "pincode": "123456"})
                self.assertIsNone(self.say(yes).question)

    def test_invalid_pin_and_unsupported_pin_preserve_fields(self):
        self.assertIn("six-digit", self.say("Flat 8, Test Road, near Tower, 12345").question)
        self.check.assert_not_called()
        self.check.return_value = False
        self.assertIn("can't deliver", self.say("123456").question)
        self.check.return_value = True
        reply = self.say("Sorry, it is 123457")
        self.assertIn("Tower", reply.question)
        self.assertIn("123457", reply.question)
        self.assertIn("Flat 8", reply.question)

    def test_missing_fields_and_decline_then_correction(self):
        self.case.draft = {}
        self.assertIn("landmark", self.say("Flat 8, Demo Road").question)
        self.assertIn("city", self.say("Test Park").question)
        self.assertIn("pincode", self.say("Demo City").question)
        self.assertIn("Demo City", self.say("123456").question)
        self.assertEqual(self.say("No").state, "waiting")
        self.assertIsNotNone(self.say("yes").question)
        self.assertIn("New Town", self.say("city: New Town").question)
        self.assertIn("New Park", self.say("landmark: New Park").question)

    def test_check_outage_during_confirmation_prevents_action(self):
        self.say("Flat 7, Demo Road, near Tower, 123456")
        self.check.side_effect = TMSError()
        self.assertIn("couldn't check", self.say("yes").question)
        self.assertIsNotNone(self.say("yes").question)

    def test_stale_yes_after_uncertain_correction_and_stop(self):
        self.say("Flat 1, Demo Road, near Park, 123456")
        self.assertEqual(self.say("Wait, that's wrong").state, "waiting")
        self.assertIsNotNone(self.say("yes").question)
        for text in ("STOP", "return it", "pay online", "tomorrow morning"):
            self.assertIsNone(address_step(self.case, text, self.check))
