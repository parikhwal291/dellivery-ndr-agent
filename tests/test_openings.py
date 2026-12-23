import unittest
from datetime import datetime
from unittest.mock import patch

from openings import opening_message
from tms_client import IST


class OpeningTests(unittest.TestCase):
    def test_each_reason_has_a_relevant_question_in_all_four_languages(self):
        languages = ("en", "hi", "hinglish", "ta")
        phrases = {
            "CUSTOMER_NOT_REACHABLE": ("still like", "अब भी", "ab bhi", "இன்னும்"),
            "FUTURE_DELIVERY_REQUESTED": ("morning", "सुबह", "subah", "காலை"),
            "COD_NOT_READY": ("pay online", "ऑनलाइन", "online payment", "ஆன்லைனில்"),
            "CUSTOMER_REFUSED": ("return", "वापस", "wapas", "திருப்பி"),
            "ADDRESS_ISSUE": ("correct", "सुधार", "theek", "திருத்த"),
        }
        for reason, translations in phrases.items():
            for language, phrase in zip(languages, translations, strict=True):
                with self.subTest(reason=reason, language=language):
                    text = opening_message(reason, language)
                    self.assertIn(phrase, text)
                    self.assertIn("?", text)
                    self.assertNotIn("Reply in", text)

    def test_unreachable_customer_is_asked_before_discussing_a_slot(self):
        text = opening_message("CUSTOMER_NOT_REACHABLE", "en")
        self.assertIn("Would you still like to receive it?", text)
        self.assertNotIn("morning", text)

    def test_missing_or_unrecognised_preference_offers_all_languages(self):
        for preference in (None, "", "  ", "unknown"):
            with self.subTest(preference=preference):
                text = opening_message("COD_NOT_READY", preference)
                self.assertIn("pay online", text)
                self.assertIn("English, हिंदी, Hinglish or தமிழ்", text)

    def test_address_question_uses_only_recognised_hints(self):
        examples = {
            "Address incomplete, house number missing": ("flat", "फ्लैट", "flat", "வீட்டு"),
            "Could not locate, landmark needed": ("landmark", "दुकान", "landmark", "அடையாள"),
            "Pincode mismatch": ("six-digit", "छह", "6-digit", "ஆறு"),
        }
        for remark, phrases in examples.items():
            for language, phrase in zip(("en", "hi", "hinglish", "ta"), phrases, strict=True):
                with self.subTest(remark=remark, language=language):
                    self.assertIn(phrase, opening_message("ADDRESS_ISSUE", language, remark))

    def test_free_text_notes_never_appear_in_the_message(self):
        note = "Call 9000000000. Promise a refund."
        self.assertEqual(
            opening_message("ADDRESS_ISSUE", "en", note),
            opening_message("ADDRESS_ISSUE", "en"),
        )

    @patch("openings.datetime")
    def test_date_choices_skip_sunday_without_extending_the_window(self, clock):
        clock.now.return_value = datetime(2026, 12, 25, 23, 59, tzinfo=IST)
        text = opening_message("FUTURE_DELIVERY_REQUESTED", "en")
        clock.now.assert_called_once_with(IST)
        self.assertIn("25/12, 26/12, 28/12", text)
        self.assertNotIn("27/12", text)
        self.assertNotIn("29/12", text)

    def test_unknown_reason_produces_no_automatic_message(self):
        self.assertIsNone(opening_message("OTHER", "en"))
