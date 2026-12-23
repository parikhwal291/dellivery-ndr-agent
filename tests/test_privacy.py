import logging
import unittest
from uuid import uuid4

import httpx

from privacy import protect
from tms_client import TMSClient


class PrivacyTests(unittest.TestCase):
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
