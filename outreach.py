"""Persist one reminder in the web chat, then route silent cases to the desk."""
from datetime import timedelta
import logging

import psycopg

from conversations import Conversations
from database import connect_database
from deadlines import DeadlineQueue


REMINDER = {
    "en": "Do you still need help with this delivery? Reply here if you'd like assistance.",
    "hi": "क्या आपको अभी भी इस डिलीवरी में मदद चाहिए? मदद के लिए यहाँ जवाब दें।",
    "hinglish": "Kya aapko abhi bhi delivery mein help chahiye? Yahin reply karein.",
    "ta": "இந்த டெலிவரிக்கு இன்னும் உதவி தேவையா? உதவி வேண்டுமெனில் இங்கே பதிலளிக்கவும்.",
}


def process_silence(chat, cid):
    """Recheck under the chat lock. An overdue handoff takes priority over a reminder."""
    with chat.db.transaction():
        case = chat.get(cid, lock=True)
        if not case.agent_can_reply or case.state != "waiting":
            return None
        clock, pending = chat.db.execute("""
            SELECT now(), EXISTS (
                SELECT 1 FROM ndr.actions a JOIN ndr.conversations c USING (account_ref, awb)
                WHERE c.id=%s AND a.status IN ('pending','unverified')
            )
        """, (cid,)).fetchone()
        if pending:
            return None
        if case.handoff_due_at and case.handoff_due_at <= clock:
            chat.db.execute("""
                UPDATE ndr.conversations SET state='handoff', reminder_due_at=NULL,
                    handoff_due_at=NULL, proposal_version=proposal_version+1 WHERE id=%s
            """, (cid,))
            chat._event(cid, "silence_handoff")
            return None
        if case.reminder_due_at:
            if case.reminder_due_at > clock:
                return case.reminder_due_at
            chat.record_outreach(cid, sender="agent", masked_text=REMINDER[case.language or "en"])
        return case.handoff_due_at


class OutreachQueue(DeadlineQueue):
    """No TMS keys required. Rebuild the timer list once when the web worker starts."""
    def restore(self, db):
        rows = db.execute("""
            SELECT account_ref, id, LEAST(reminder_due_at, handoff_due_at)
            FROM ndr.conversations WHERE state='waiting' AND operator_id IS NULL
              AND (reminder_due_at IS NOT NULL OR handoff_due_at IS NOT NULL)
        """).fetchall()
        for account, cid, due in rows:
            self.schedule((account, cid), due)

    def process(self, key):
        try:
            with connect_database(google_dns=self.google_dns) as db:
                if key is None:
                    self.restore(db)
                    return
                account, cid = key
                next_due = process_silence(Conversations(db, account), cid)
                if next_due:
                    self.schedule(key, next_due)
        except LookupError:
            # A deleted case no longer needs attention.
            return
        except (SystemExit, psycopg.Error):
            logging.getLogger("uvicorn.error").warning("Chat deadline check failed. Retrying in one minute.")
            self.schedule(key, self.now() + timedelta(minutes=1))
