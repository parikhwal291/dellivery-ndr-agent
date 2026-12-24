"""Keep originals in storage and out of every existing chat response."""
from unittest.mock import Mock, patch

from eval_routes import latest_report
from open_chat import link
from poll_ndrs import save_reports
from tests.sandbox_case import RouteCase


class PrivateTranscriptTests(RouteCase):
    def stored(self, cid):
        return self.db.execute("""
            SELECT raw_text, masked_text FROM ndr.messages
            WHERE conversation_id=%s AND sender='customer' ORDER BY id
        """, (cid,)).fetchall()

    def test_eval_stores_verbatim_and_preserves_masking_and_stop(self):
        self.open_chat()
        model = self.api.app.state.model = Mock()
        text = "  Could you come later? My phone is 9000012345.  "
        self.assertNotIn("9000012345", self.say(text))
        self.assertEqual(self.stored(self.cid), [(text, "[PHONE]")])
        self.assertNotIn("9000012345", repr(self.chat.history(self.cid)))
        model.choose.assert_not_called()
        stop = "Please stop messaging me"
        self.assertTrue(self.say(stop))
        self.assertIsNone(self.say(stop))
        self.assertIsNone(self.say("yes"))
        self.assertEqual(self.stored(self.cid)[-1], (stop, "[STOP]"))
        self.assertEqual(len(self.stored(self.cid)), 2)
        events = self.db.execute("""
            SELECT event_code FROM ndr.timeline_events WHERE conversation_id=%s
        """, (self.cid,)).fetchall()
        self.assertNotIn("9000012345", repr(events))

    def test_choice_and_schedule_store_the_original_customer_messages(self):
        self.reason = "COD_NOT_READY"
        self.open_chat()
        choice = "  pay online  "
        schedule = "  tomorrow evening  "
        self.assertTrue(self.say(choice))
        self.assertTrue(self.say(schedule))
        self.assertEqual([raw for raw, _ in self.stored(self.cid)], [choice, schedule])
        self.assertFalse(self.posts)

    def test_private_address_turns_store_original_but_customer_history_is_masked(self):
        self.reason = "ADDRESS_ISSUE"
        report, _ = latest_report(self.client, self.secret, "demo")
        save_reports(self.db, self.account, [report])
        token = link(self.db, self.secret, "demo").split("#")[1]
        headers = {"X-Chat-Token": token}
        with patch("customer_chat.configured_api_key", return_value=self.secret), \
                patch("customer_chat.TMSClient", return_value=self.client):
            history = self.api.post("/api/chat/history", headers=headers)
            self.assertEqual(history.status_code, 200)
            version = history.json()["version"]
            text = "Flat 19, Invented Road, pincode 12345"
            result = self.api.post("/api/chat/messages", headers=headers, json={"text": text, "version": version})
            self.assertEqual(result.status_code, 200)
            self.assertNotIn("Invented Road", result.text)
        cid = self.db.execute("SELECT id FROM ndr.conversations WHERE account_ref=%s", (self.account,)).fetchone()[0]
        self.assertEqual(self.stored(cid), [(text, "[ADDRESS]")])

    def test_public_demo_only_retains_masked_text(self):
        from customer_chat import access

        data = self.api.post("/api/chat/demo", json={"reason": "CUSTOMER_NOT_REACHABLE", "language": "ta"}).json()
        account = access(data["token"])[0]
        self.addCleanup(self.cleanup, account)
        result = self.api.post("/api/chat/messages", headers={"X-Chat-Token": data["token"]},
                               json={"text": "நாளை காலை", "version": data["version"]})
        self.assertEqual(result.status_code, 200)
        cid = self.db.execute("SELECT id FROM ndr.conversations WHERE account_ref=%s", (account,)).fetchone()[0]
        self.assertEqual([raw for raw, _ in self.stored(cid)], [None])
