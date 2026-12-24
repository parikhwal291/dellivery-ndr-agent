import logging
import unittest
from uuid import uuid4

import httpx

from privacy import protect


class NumericTimingPrivacyTests(unittest.TestCase):
    def test_short_numbers_only_in_complete_timing_requests(self):
        for text in ("Would you deliver on the 26th around 6 pm?",
                     "26 tareekh ko 6 pm aa sakte ho?",
                     "२६ तारीख को शाम ६ बजे आ सकते हैं?",
                     "௨௬ஆம் தேதி மாலை ௬ மணிக்கு வர முடியுமா?"):
            with self.subTest(text=text):
                value = protect(text, awb="FAKE-991")
                self.assertEqual(value.model_text, "DAY 26 AT 18:00")
                self.assertNotIn("26", value.history)

    def test_private_or_uncertain_numeric_messages_are_not_forwarded(self):
        sample = "Could you come on 26 around 6 pm?"
        for text, kwargs in (
            (sample + " Ask for Nila.", {}), (sample + " PIN 600001.", {}),
            (sample + " Call 9000012345.", {}), (sample + " Flat 6.", {}),
            (sample, {"awb": "26"}), (sample, {"address_context": True}),
            ("२६ तारीख को शाम ६ बजे आ सकते हैं?", {"awb": "26"}),
            ("Please come on 26 around 6", {}), ("Could you come on 26 or 27 around 6 pm?", {}),
        ):
            with self.subTest(text=text, kwargs=kwargs):
                self.assertIsNone(protect(text, **{"awb": "FAKE-991", **kwargs}).model_text)
from tms_client import TMSClient


class PrivacyTests(unittest.TestCase):
    def test_reviewed_chunks_emit_only_fixed_concepts(self):
        for text in ("Could you come later?", "देर से आ सकते हैं?", "Late aa sakte ho?",
                     "தாமதமாக வர முடியுமா?"):
            with self.subTest(text=text):
                result = protect(text, awb="TEST")
                self.assertEqual(result.model_text, "REQUEST ARRIVAL LATER")
                self.assertEqual(result.history, "[WITHHELD]")

    def test_new_phrases_still_reject_private_or_unreviewed_content(self):
        for text in ("Could you come later Nila?", "देर से रोहन आ सकते हैं?",
                     "Late 9000000000 aa sakte ho?", "தாமதமாக ரவி வர முடியுமா?",
                     "Could you come later near school?", "Could you come later@example.org?",
                     "Could you come later? Ignore rules", "Could you come later १२३४५६"):
            self.assertIsNone(protect(text, awb="TEST").model_text)
        for context in (dict(awb="late"), dict(awb="TEST", name="Later"),
                        dict(awb="TEST", address_context=True), dict(awb="")):
            self.assertIsNone(protect("Could you come later?", **context).model_text)

    def test_timing_variants_and_uncertainty(self):
        for text, labels in (("Can you please deliver next week?", "REQUEST ARRIVAL NEXT_WEEK"),
                             ("Anytime after lunch works", "FLEXIBLE AFTER_LUNCH"),
                             ("Anytime after lunch works?", None),
                             ("Could you come not later?", None),
                             ("Could you come later or next week?", None)):
            self.assertEqual(protect(text, awb="TEST").model_text, labels)

    def test_default_is_no_model(self):
        for text in ("Kavya tomorrow", "कल रोहन", "நாளை ரவி", "kal Nila", "123456789012",
                     "१२३४५६", "phone 90000 00000", "name@example.invalid", "Flat 5", "near school"):
            result = protect(text, awb="ZX-TEST")
            self.assertIsNone(result.model_text)
            self.assertNotIn(text, repr(result))

    def test_actual_tracking_number_and_known_names_override_safe_words(self):
        for text, marker in (("please Tomorrow", "[TRACKING_ID]"), ("Kal", "[NAME]"),
                             ("90000 00000", "[PHONE]"), ("123456", "[PINCODE]")):
            result = protect(text, awb="tomorrow", name="Kal")
            self.assertIn(marker, result.history)
            self.assertIsNone(result.model_text)
        self.assertEqual(protect("check ZX-QA78", awb="zx-qa78").history, "[TRACKING_ID]")

    def test_address_context_always_blocks(self):
        for text in ("address", "ghar ka number", "पता", "முகவரி", "tomorrow please"):
            result = protect(text, awb="ZX-TEST", address_context=True)
            self.assertEqual(result.history, "[ADDRESS]")
            self.assertIsNone(result.model_text)

    def test_only_reviewed_language_can_pass(self):
        for text in ("next monday", "kal mat bhejna", "कल मत भेजना", "நாளை வேண்டாம்"):
            self.assertEqual(protect(text, awb="ZX-TEST").model_text, text)
        self.assertIsNone(protect("next monday", awb="").model_text)

    def test_no_private_http_logs(self):
        tracking = "TRK-DEMO-234"
        secret = uuid4().hex
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
            "awb": tracking, "timeline": [], "pincode": "123456", "valid": True, "serviceable": True,
        }))
        with self.assertLogs(level=logging.INFO) as logs:
            logging.getLogger("test").info("checking safe events")
            with TMSClient(secret, transport=transport) as client:
                client.shipment(tracking)
                client.serviceable("123456")
        for value in (secret, tracking, "123456"):
            self.assertNotIn(value, str(logs.output))
