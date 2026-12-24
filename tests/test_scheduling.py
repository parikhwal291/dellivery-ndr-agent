"""Rules only. Freeze the message time so tests never depend on today's date."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from uuid import uuid4

from conversations import Conversation
from scheduling import schedule_step
from tms_client import IST


FRIDAY = datetime(2026, 12, 25, 11, tzinfo=IST)


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.case = Conversation(uuid4(), "CUSTOMER_NOT_REACHABLE", "en", "waiting",
                                 None, False, {}, 0, None, None, None)

    def say(self, text, when=FRIDAY):
        result = schedule_step(self.case, text, received_at=when)
        self.case = replace(self.case, draft=result.draft, language=result.language,
                            state=result.state, proposal_version=result.version)
        return result

    def test_yes_to_opening_is_not_booking_consent(self):
        result = self.say("Yes")
        self.assertIsNone(result.confirmed_version)
        self.assertIn("date", result.question)
        self.assertEqual(self.say("tomorrow").state, "waiting")
        self.assertIn("morning", self.say("yes").question)
        result = self.say("evening")
        self.assertIn("26/12/2026", result.question)
        self.assertIn("evening", result.question)
        self.assertIsNone(result.confirmed_version)
        self.assertEqual(self.say("Yes, correct").confirmed_version, result.version)

    def test_slot_first_then_date_and_correction(self):
        self.assertIn("date", self.say("morning").question)
        old = self.say("26/12")
        self.assertEqual(old.state, "confirming")
        changed = self.say("Actually evening")
        self.assertGreater(changed.version, old.version)
        self.assertEqual(changed.draft["body"]["date"], "2026-12-26")
        self.assertEqual(changed.draft["body"]["slot"], "evening")
        self.assertIsNone(changed.confirmed_version)
        moved = self.say("2026-12-28")
        self.assertIn("evening", moved.question)
        self.assertIn("28/12/2026", moved.question)

    def test_invalid_date_clears_old_date_and_keeps_slot(self):
        self.say("tomorrow morning")
        result = self.say("day after tomorrow")
        self.assertIn("Sunday", result.question)
        self.assertNotIn("27/12", result.question)
        self.assertIn("28/12", result.question)
        self.assertIsNone(self.say("yes").confirmed_version)
        self.assertIn("morning", self.say("28/12").question)

    def test_outside_window_or_invalid_date_never_reuses_old_proposal(self):
        for date in ("24/12", "29/12", "31/02", "2026-12-32", "01/01/2028"):
            with self.subTest(date=date):
                self.say("tomorrow afternoon")
                self.assertEqual(self.say(date).state, "waiting")
                self.assertIsNone(self.say("OK").confirmed_version)

    def test_unclear_correction_and_no_invalidate_confirmation(self):
        for text in ("No", "Next Monday", "not tomorrow", "morning or afternoon",
                     "don't send it back", "26/12 or 28/12", "Yes but wait"):
            with self.subTest(text=text):
                old = self.say("tomorrow evening")
                result = self.say(text)
                self.assertEqual(result.state, "waiting")
                self.assertGreater(result.version, old.version)
                self.assertIsNone(self.say("yes").confirmed_version)

    def test_neutral_uncertainty_repeats_the_exact_slot(self):
        for text in ("Maybe", "Yes?", "I am not sure", "क्या कहा?", "samajh nahi aaya", "புரியவில்லை"):
            with self.subTest(text=text):
                proposed = self.say("tomorrow evening")
                again = self.say(text)
                self.assertEqual(again.state, "confirming")
                self.assertEqual(again.draft, proposed.draft)
                self.assertIn("26/12/2026", again.question)
                self.assertIsNone(again.confirmed_version)
                self.assertEqual(self.say("ji haan").confirmed_version, again.version)

    def test_ist_midnight_and_expiry_on_confirmation(self):
        before = datetime(2026, 12, 25, 18, 29, tzinfo=timezone.utc)
        after = before + timedelta(minutes=1)
        self.assertIn("25/12/2026", self.say("today evening", before).question)
        self.assertIsNone(self.say("Yes", after).confirmed_version)
        self.assertIn("26/12/2026", self.say("today evening", after).question)

    def test_year_rollover(self):
        when = datetime(2026, 12, 31, 23, tzinfo=IST)
        self.assertIn("01/01/2027", self.say("01/01 morning", when).question)

    def test_four_languages_and_language_switch(self):
        for text, label in (("tomorrow morning", "morning"), ("kal shaam", "shaam"),
                            ("कल दोपहर", "दोपहर"), ("நாளை மாலை", "மாலை")):
            self.assertIn(label, self.say(text).question)
        self.assertIn("शाम", self.say("हिंदी").question)
        self.assertEqual(self.say("OK").language, "hi")

    def test_other_flows_and_blocked_cases_get_no_scheduling_decision(self):
        for text in ("No", "Not sure", "STOP", "Return it", "I already paid", "Change my address", "pay online"):
            self.assertIsNone(schedule_step(self.case, text, received_at=FRIDAY))
        for case in (replace(self.case, blocked=True), replace(self.case, operator_id="desk"),
                     replace(self.case, state="pending"), replace(self.case, state="closed")):
            self.assertIsNone(schedule_step(case, "tomorrow morning", received_at=FRIDAY))
        for reason in ("CUSTOMER_REFUSED", "COD_NOT_READY", "ADDRESS_ISSUE"):
            case = replace(self.case, reason_code=reason)
            self.assertIsNone(schedule_step(case, "Yes", received_at=FRIDAY))
