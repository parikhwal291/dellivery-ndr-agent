"""Set RUN_NEON_TESTS=1 to run against the installed schema with rolled-back records."""

from datetime import datetime, timedelta, timezone
import os
import unittest
from uuid import uuid4

from conversations import Conversations
from database import connect_database
from poll_ndrs import Report, save_reports
from reattempts import Reattempts
from tms_client import IST, TMSClient


@unittest.skipUnless(os.getenv("RUN_NEON_TESTS") == "1", "Requires an explicit Neon test run")
class ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = cls.enterClassContext(connect_database(google_dns=os.getenv("NEON_GOOGLE_DNS") == "1"))

    def setUp(self):
        self.enterContext(self.db.transaction(force_rollback=True))
        self.client = self.enterContext(TMSClient(uuid4().hex))
        self.account = self.client.account_ref
        self.chat = Conversations(self.db, self.account)
        self.add_report("one")

    def add_report(self, ndr_id, reason="CUSTOMER_NOT_REACHABLE"):
        report = Report(
            ndr_id, f"test-{ndr_id}", "Example", "test-customer", reason,
            1, datetime.now(timezone.utc), "en",
        )
        save_reports(self.db, self.account, [report])

    def test_open_once_and_restore_history_without_resetting_deadlines(self):
        cid, opening = self.chat.start("one")
        self.assertIn("still like", opening)
        saved = self.chat.get(cid)
        self.assertEqual(saved.state, "waiting")
        self.assertEqual(saved.reminder_due_at - saved.contacted_at, timedelta(minutes=30))
        self.assertEqual(saved.handoff_due_at - saved.contacted_at, timedelta(minutes=60))
        reopened = Conversations(self.db, self.account)
        self.assertEqual(reopened.start("one"), (cid, None))
        self.assertEqual(reopened.get(cid), saved)
        self.assertEqual([m.masked_text for m in reopened.history(cid)], [opening])

    def test_reply_cancels_silence_timers_and_preserves_language_and_proposal(self):
        cid, _ = self.chat.start("one")
        reply = self.chat.record_reply(cid, masked_text="Haan, kal shaam.", language="hinglish")
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        version = Reattempts(self.db, self.client).propose(cid, day.isoformat(), "evening")
        question = f"{day.isoformat()} shaam ko delivery confirm kar dein?"
        self.assertTrue(self.chat.record_question(cid, reply_to=reply, masked_text=question))
        self.chat.record_reply(cid, masked_text="OK")
        case = self.chat.get(cid)
        self.assertIsNone(case.reminder_due_at)
        self.assertIsNone(case.handoff_due_at)
        self.assertEqual(case.language, "hinglish")
        self.assertEqual(case.state, "confirming")
        self.assertEqual(case.proposal_version, version)
        self.assertEqual(case.draft["body"]["slot"], "evening")
        self.assertEqual([m.sender for m in self.chat.history(cid)], ["agent", "customer", "agent", "customer"])

    def test_schedule_reopens_with_corrected_version_without_booking(self):
        when = datetime(2026, 12, 25, 11, tzinfo=IST)
        cid, _ = self.chat.start("one")
        self.chat.schedule_turn(cid, "kal", received_at=when)
        reopened = Conversations(self.db, self.account)
        first = reopened.schedule_turn(cid, "subah", received_at=when)
        corrected = reopened.schedule_turn(cid, "shaam", received_at=when)
        self.assertGreater(corrected.version, first.version)
        self.assertIn("26/12/2026", corrected.question)
        self.assertEqual(self.chat.get(cid).draft["body"]["slot"], "evening")
        stale = self.chat.schedule_turn(cid, "Haan", received_at=when, expected_version=first.version)
        self.assertIsNone(stale.confirmed_version)
        self.assertEqual(stale.question, corrected.question)
        accepted = self.chat.schedule_turn(cid, "Haan", received_at=when)
        self.assertEqual(accepted.confirmed_version, corrected.version)
        self.assertIsNone(accepted.question)
        self.assertIsNone(self.chat.get(cid).reminder_due_at)
        self.assertEqual(self.chat.history(cid)[-2].masked_text, corrected.question)
        self.assertFalse(self.db.execute(
            "SELECT 1 FROM ndr.actions WHERE conversation_id=%s", (cid,)
        ).fetchone())

    def test_changing_to_a_return_disarms_the_slot(self):
        when = datetime(2026, 12, 25, 11, tzinfo=IST)
        cid, _ = self.chat.start("one")
        proposed = self.chat.schedule_turn(cid, "tomorrow morning", received_at=when)
        self.assertIsNone(self.chat.schedule_turn(cid, "Return it", received_at=when))
        case = self.chat.get(cid)
        self.assertEqual(case.draft, {})
        self.assertGreater(case.proposal_version, proposed.version)
        self.assertIsNone(self.chat.schedule_turn(cid, "Yes", received_at=when).confirmed_version)

    def test_ignore_stale_and_duplicate_agent_questions(self):
        cid, _ = self.chat.start("one")
        old = self.chat.record_reply(cid, masked_text="Tomorrow")
        latest = self.chat.record_reply(cid, masked_text="Actually, Friday")
        self.assertFalse(self.chat.record_question(cid, reply_to=old, masked_text="Tomorrow?"))
        self.assertTrue(self.chat.record_question(cid, reply_to=latest, masked_text="Friday?"))
        self.assertFalse(self.chat.record_question(cid, reply_to=latest, masked_text="Friday?"))

    def test_takeover_preserves_customer_reply_and_stops_agent(self):
        cid, _ = self.chat.start("one")
        self.db.execute("UPDATE ndr.conversations SET operator_id = 'desk' WHERE id = %s", (cid,))
        reply = self.chat.record_reply(cid, masked_text="Please help")
        self.assertIsNotNone(reply)
        self.assertFalse(self.chat.record_question(cid, reply_to=reply, masked_text="When?"))
        self.assertEqual(self.chat.history(cid)[-1].sender, "customer")

    def test_existing_opt_out_blocks_new_and_active_conversations(self):
        cid, _ = self.chat.start("one")
        reply = self.chat.record_reply(cid, masked_text="Hello")
        self.add_report("two")
        self.db.execute("""
            INSERT INTO ndr.opt_outs (account_ref, customer_ref) VALUES (%s, 'test-customer')
        """, (self.account,))
        other, opening = self.chat.start("two")
        self.assertIsNone(opening)
        self.assertEqual(self.chat.history(other), [])
        self.assertFalse(self.chat.record_question(cid, reply_to=reply, masked_text="When?"))

    def test_account_isolation(self):
        cid, _ = self.chat.start("one")
        other = Conversations(self.db, uuid4().hex)
        with self.assertRaises(LookupError):
            other.start("one")
        with self.assertRaises(LookupError):
            other.record_reply(cid, masked_text="Hello")
        self.assertEqual(other.history(cid), [])

    def test_address_hint_and_unknown_reason(self):
        self.add_report("two", "ADDRESS_ISSUE")
        _, text = self.chat.start("two", courier_remark="Pincode mismatch")
        self.assertIn("six-digit", text)
        self.add_report("three", "UNKNOWN")
        cid, text = self.chat.start("three")
        self.assertIsNone(text)
        self.assertEqual(self.chat.get(cid).state, "handoff")
        self.assertIsNone(self.chat.get(cid).contacted_at)
