"""Advance saved deadlines on fictional chats. Never sleep for 30 minutes in a test."""
from contextlib import nullcontext
from datetime import timedelta
import unittest
from unittest.mock import patch
from uuid import UUID

from intents import interpret_reply
from outreach import OutreachQueue, REMINDER, process_silence
from safety_flow import TEXT
from tests.sandbox_case import RouteCase, SandboxCase


class IdleTests(unittest.TestCase):
    def test_future_cancelled_and_empty_timers_do_not_touch_neon(self):
        queue = OutreachQueue()
        key = ("demo", "one")
        with patch("outreach.connect_database") as connect:
            self.assertFalse(queue.run_due())
            queue.schedule(key, queue.now() + timedelta(minutes=30))
            self.assertFalse(queue.run_due())
            queue.cancel(key)
            self.assertFalse(queue.run_due())
            connect.assert_not_called()

    def test_all_languages_have_local_replies_and_human_requests(self):
        for language, request in (("en", "Human please"), ("hinglish", "agent se baat karni hai"),
                                  ("hi", "एजेंट से बात करें"), ("ta", "ஊழியரிடம் பேச வேண்டும்")):
            self.assertEqual(interpret_reply(request).kind, "handoff")
            self.assertTrue(REMINDER[language])
            for phrases in TEXT.values():
                self.assertTrue(phrases[language])


class SilenceTests(SandboxCase):
    def test_automatic_opening_private_link_and_restart(self):
        from open_chat import link
        from customer_chat import access
        from poll_ndrs import NDRPoller, load_reports
        from tests.test_poll_ndrs import example

        queue = OutreachQueue()
        start = queue.now() - timedelta(minutes=5)
        old = example()
        old["attempted_at"] = (start - timedelta(minutes=1)).isoformat()
        new = dict(old, ndr_id="fresh", awb="fresh", attempted_at=queue.now().isoformat(),
                   courier_remark="Could not locate, landmark needed")
        new["customer"] = dict(old["customer"], preferred_language="ta")
        with patch("poll_ndrs.connect_database", return_value=nullcontext(self.db)):
            poller = NDRPoller(self.secret, outreach=queue, start_at=start)
            poller.known = {}
            self.assertEqual(poller._sync_page([old, new]), 2)
            restarted = NDRPoller(self.secret, outreach=queue, start_at=start)
            restarted.known = load_reports(self.db, self.account)
            self.assertEqual(restarted._sync_page([old, new]), 0)
        self.assertEqual(len(queue.deadlines), 1)
        url = link(self.db, self.secret, "fresh", hosted=True)
        with patch("customer_chat.configured_api_key", return_value=self.secret):
            account, cid, _ = access(url.split("#")[1])
        case = self.chat.get(cid)
        self.assertEqual(case.language, "ta")
        self.assertEqual(case.draft["kind"], "address")
        self.assertEqual(case.reminder_due_at, queue.deadlines[(account, cid)])
        self.assertEqual(case.handoff_due_at - case.reminder_due_at, timedelta(minutes=30))
        self.assertEqual(len(self.chat.history(cid)), 1)
        self.assertEqual(self.db.execute(
            "SELECT state FROM ndr.conversations WHERE account_ref=%s AND ndr_id=%s",
            (account, old["ndr_id"])).fetchone(), ("new",))
        self.due(cid)
        process_silence(self.chat, cid)
        process_silence(self.chat, cid)
        self.assertEqual(len(self.chat.history(cid)), 2)

    def due(self, cid, *, late=False):
        self.db.execute("""
            UPDATE ndr.conversations SET reminder_due_at=now()-interval '1 minute',
              handoff_due_at=CASE WHEN %s THEN now()-interval '1 minute' ELSE now()+interval '29 minutes' END
            WHERE id=%s
        """, (late, cid))

    def test_restart_then_one_reminder_then_desk(self):
        cid = self.start(language="ta")
        self.assertEqual(process_silence(self.chat, cid), self.chat.get(cid).reminder_due_at)
        self.assertEqual(len(self.chat.history(cid)), 1)
        self.due(cid)
        queue = OutreachQueue()
        queue.restore(self.db)
        key = (self.account, cid)
        self.assertIn(key, queue.deadlines)
        with patch("outreach.connect_database", return_value=nullcontext(self.db)):
            queue.process(key)
        restored = OutreachQueue()
        restored.restore(self.db)
        self.assertEqual(restored.deadlines[key], self.chat.get(cid).handoff_due_at)
        process_silence(self.chat, cid)
        reminder = self.chat.history(cid)[-1]
        self.assertEqual((reminder.kind, reminder.masked_text), ("reminder", REMINDER["ta"]))
        self.db.execute("UPDATE ndr.conversations SET handoff_due_at=now() WHERE id=%s", (cid,))
        self.assertIsNone(process_silence(self.chat, cid))
        self.assertEqual(self.chat.get(cid).state, "handoff")
        self.assertEqual(len(self.chat.history(cid)), 2)
        self.assertNotIn(key, self._restored_keys())

    def _restored_keys(self):
        queue = OutreachQueue()
        queue.restore(self.db)
        return queue.deadlines

    def test_waking_after_both_deadlines_skips_late_reminder(self):
        cid = self.start()
        self.due(cid, late=True)
        process_silence(self.chat, cid)
        self.assertEqual(self.chat.get(cid).state, "handoff")
        self.assertEqual(len(self.chat.history(cid)), 1)

    def test_customer_stop_cancels_all_shipment_timers(self):
        first = self.start("first")
        second = self.start("second")
        queue = OutreachQueue()
        self.service.outreach = queue
        for cid in (first, second):
            self.due(cid)
            queue.schedule((self.account, cid), queue.now())
        self.service.stop(first)
        self.assertFalse(queue.run_due())
        for cid in (first, second):
            self.assertIsNone(process_silence(self.chat, cid))
            self.assertFalse(any(m.kind == "reminder" for m in self.chat.history(cid)))

    def test_cleanup_recovers_from_disconnected_test_database(self):
        self.start()
        self.db.close()
        self.cleanup()
        from database import connect_database
        with connect_database(google_dns=self.dns) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM ndr.shipments WHERE account_ref=%s",
                                         (self.account,)).fetchone())

    def test_pending_action_on_shipment_prevents_outreach(self):
        cid = self.start()
        self.due(cid)
        self.db.execute("""
            INSERT INTO ndr.actions (conversation_id, account_ref, awb, proposal_version, kind, request_body)
            VALUES (%s,%s,'one',1,'reattempt','{}')
        """, (cid, self.account))
        self.assertIsNone(process_silence(self.chat, cid))
        self.assertEqual(len(self.chat.history(cid)), 1)

    def test_reply_before_or_after_reminder_cancels_silence(self):
        for sent in (True, False):
            cid = self.start(str(sent))
            self.due(cid)
            if sent:
                process_silence(self.chat, cid)
            self.chat.record_reply(cid, masked_text="[REPLY]")
            self.assertIsNone(process_silence(self.chat, cid))
            self.assertEqual(self.chat.get(cid).state, "waiting")
            self.assertEqual(sum(m.kind == "reminder" for m in self.chat.history(cid)), int(sent))

    def test_late_worker_respects_owner_and_stop(self):
        cid = self.start()
        self.due(cid)
        self.db.execute("UPDATE ndr.conversations SET operator_id='desk' WHERE id=%s", (cid,))
        self.assertIsNone(process_silence(self.chat, cid))
        self.assertEqual(len(self.chat.history(cid)), 1)
        self.service.stop(cid)
        self.assertIsNone(process_silence(self.chat, cid))
        self.assertEqual(self.chat.history(cid)[-1].kind, "stop_ack")


class SafetyRouteTests(RouteCase):
    def test_human_handoff_cancels_timer_and_stops_bot(self):
        self.open_chat()
        key = (self.account, UUID(self.cid))
        self.assertIn(key, self.api.app.state.outreach.deadlines)
        self.assertEqual(self.say("Human please"), TEXT["handoff"]["en"])
        self.assertNotIn(key, self.api.app.state.outreach.deadlines)
        self.assertEqual(self.chat.get(self.cid).state, "handoff")
        self.assertIsNone(self.say("tomorrow morning"))
        self.assertEqual(self.chat.history(self.cid)[-1].sender, "customer")
        self.assertTrue(self.say("STOP"))
        self.assertIsNone(self.say("STOP"))

    def test_abuse_closes_once_without_opt_out_or_return(self):
        self.open_chat()
        self.say("return it")
        self.assertEqual(self.say("You idiots, stop wasting my time"), TEXT["close_politely"]["en"])
        self.assertEqual(self.chat.get(self.cid).state, "closed")
        self.assertFalse(self.chat.get(self.cid).blocked)
        self.assertIsNone(self.say("yes"))
        self.assertEqual(self.posts, [])
        self.assertFalse(self.db.execute("SELECT 1 FROM ndr.actions WHERE conversation_id=%s",
                                         (self.cid,)).fetchone())

    def test_refund_and_off_topic_clear_proposal_and_redirect(self):
        self.reason = "FUTURE_DELIVERY_REQUESTED"
        self.open_chat()
        self.say("pay online")
        answer = self.say("Please give me a discount")
        self.assertIn(TEXT["no_promise"]["en"], answer)
        self.assertNotIn("{dates}", answer)
        self.assertEqual(self.chat.get(self.cid).draft, {})
        self.assertIn(TEXT["redirect"]["hi"], self.say("आज मैच कौन जीता?"))
        self.assertEqual(self.chat.get(self.cid).state, "waiting")
        self.assertEqual(self.posts, [])

    def test_second_unclear_turn_goes_to_desk(self):
        self.open_chat()
        self.assertIn("still like", self.say("Maybe"))
        self.assertEqual(self.say("I'm unsure"), TEXT["handoff"]["en"])
        self.assertEqual(self.chat.get(self.cid).state, "handoff")
