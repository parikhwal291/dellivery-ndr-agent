import unittest

from privacy_eval import PARAPHRASES, REVIEWED, eligible, measure, report, sensitive_cases
from privacy import protect


class PrivacyEvalTests(unittest.TestCase):
    def test_reviewed_controls_and_rules_first(self):
        self.assertEqual(set(PARAPHRASES), {"en", "hi", "hinglish", "ta"})
        for language, phrase in REVIEWED.items():
            self.assertNotIn(phrase, PARAPHRASES[language])
            self.assertTrue(eligible(phrase), language)
        self.assertIsNotNone(protect("tomorrow morning", awb="TEST").model_text)
        self.assertFalse(eligible("tomorrow morning"))
        self.assertFalse(eligible("STOP"))

    def test_sensitive_examples_stay_local_and_out_of_history(self):
        for language in PARAPHRASES:
            for index, (text, context) in enumerate(sensitive_cases(language)):
                with self.subTest(language=language, index=index):
                    result = protect(text, **context)
                    self.assertIsNone(result.model_text)
                    self.assertRegex(result.history, r"^\[[A-Z_]+\]$")

    def test_report_contains_counts_only(self):
        summary = report()
        for language, examples in PARAPHRASES.items():
            total, unclear, allowed, control, private, exposed = measure(language)
            self.assertEqual((total, control, private, exposed), (8, 1, 24, 0))
            self.assertEqual((unclear, allowed), (8, 2))
            self.assertLessEqual(allowed, unclear)
            self.assertLessEqual(unclear, total)
            for text in (*examples, *(text for text, _ in sensitive_cases(language))):
                self.assertNotIn(text, summary)
