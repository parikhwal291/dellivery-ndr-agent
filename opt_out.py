"""Commit STOP before doing network I/O. Background work never produces chat messages."""
from datetime import datetime, timedelta, timezone
from threading import Condition
from time import sleep

import psycopg

from database import connect_database
from reattempts import AddressUpdates, Reattempts
from tms_client import MAX_ATTEMPTS, TMSClient, TMSError


ACK = {
    "en": "You've opted out. We won't message you again.",
    "hi": "आपने संदेश बंद कर दिए हैं। हम आपको अब कोई संदेश नहीं भेजेंगे।",
    "hinglish": "Aapne messages band kar diye hain. Hum ab aapko message nahi bhejenge.",
    "ta": "செய்திகள் நிறுத்தப்பட்டன. இனி உங்களுக்கு செய்தி அனுப்ப மாட்டோம்.",
}


def now():
    return datetime.now(timezone.utc)


class OptOuts:
    def __init__(self, db, client, secret, queue):
        self.db = db
        self.client = client
        self.account = client.account_ref
        self.secret = secret
        self.queue = queue

    def _save(self, cid, language):
        if not self.db.autocommit or self.db.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise RuntimeError("STOP requires a dedicated connection.")
        with self.db.transaction():
            row = self.db.execute("""
                SELECT s.customer_ref, c.awb, c.language FROM ndr.conversations c
                JOIN ndr.shipments s USING (account_ref, awb)
                WHERE c.account_ref=%s AND c.id=%s
            """, (self.account, cid)).fetchone()
            if not row:
                raise LookupError("Unknown conversation.")
            customer, awb, saved_language = row
            # The unique contact row elects one acknowledgement even for simultaneous STOPs.
            first = self.db.execute("""
                INSERT INTO ndr.opt_outs (account_ref, customer_ref) VALUES (%s,%s)
                ON CONFLICT DO NOTHING RETURNING blocked_at
            """, (self.account, customer)).fetchone()
            if not first:
                return None
            self.db.execute("""
                UPDATE ndr.conversations c SET state='closed', operator_id=NULL, draft='{}',
                    reminder_due_at=NULL, handoff_due_at=NULL
                FROM ndr.shipments s WHERE s.account_ref=%s AND s.customer_ref=%s
                    AND c.account_ref=s.account_ref AND c.awb=s.awb
                    AND c.state NOT IN ('resolved','closed')
            """, (self.account, customer))
            version = self.db.execute("""
                UPDATE ndr.conversations SET proposal_version=proposal_version+1
                WHERE id=%s RETURNING proposal_version
            """, (cid,)).fetchone()[0]
            ack = ACK.get(language or saved_language, ACK["en"])
            self.db.execute("""
                INSERT INTO ndr.messages (conversation_id,sender,kind,masked_text)
                VALUES (%s,'customer','chat','[STOP]'), (%s,'agent','stop_ack',%s)
            """, (cid, cid, ack))
            self._event(cid, "contact_blocked")
            key = self.db.execute("""
                INSERT INTO ndr.actions (conversation_id,account_ref,awb,proposal_version,
                                         kind,request_body,retry_due_at)
                VALUES (%s,%s,%s,%s,'opt-out','{}',now()) RETURNING idempotency_key
            """, (cid, self.account, awb, version)).fetchone()[0]
        return ack, key, awb

    def _event(self, cid, code):
        self.db.execute("INSERT INTO ndr.timeline_events (conversation_id,event_code) VALUES (%s,%s)",
                        (cid, code))

    def stop(self, cid, language=None):
        saved = self._save(cid, language)
        if not saved:
            return None
        ack, key, awb = saved
        try:
            self._sync(key, cid, awb, 0)
        except (psycopg.Error, ValueError):
            # The block and retry record have already committed.
            self.queue.schedule(self.secret, now() + timedelta(minutes=1))
        return ack

    def _verified(self, awb):
        try:
            return self.client.shipment(awb).get("opted_out") is True
        except TMSError:
            return False

    def _sync(self, key, cid, awb, count):
        # After a restart the previous POST may have worked before the process died.
        success = count > 0 and self._verified(awb)
        for index in range(MAX_ATTEMPTS):
            if success:
                break
            if index:
                sleep(2 ** (index - 1))
            claimed = self.db.execute("""
                UPDATE ndr.actions SET attempt_count=attempt_count+1
                WHERE idempotency_key=%s AND attempt_count=%s AND status='pending'
                RETURNING attempt_count
            """, (key, count)).fetchone()
            if not claimed:
                return
            count = claimed[0]
            try:
                self.client.write_action(awb, "opt-out", {}, idempotency_key=str(key))
                success = True
            except TMSError:
                success = self._verified(awb)
        delay = min(3600, 60 * 2 ** min(6, (count - 1) // MAX_ATTEMPTS))
        due = None if success else now() + timedelta(seconds=delay)
        with self.db.transaction():
            updated = self.db.execute("""
                UPDATE ndr.actions SET status=%s, retry_due_at=%s
                WHERE idempotency_key=%s AND status='pending' AND attempt_count=%s
            """, ("succeeded" if success else "pending", due, key, count))
            if updated.rowcount:
                self._event(cid, "opt_out_synced" if success else "opt_out_retry_due")
        if due:
            self.queue.schedule(self.secret, due)

    def recover(self):
        rows = self.db.execute("""
            SELECT idempotency_key, conversation_id, awb, attempt_count, retry_due_at
            FROM ndr.actions WHERE account_ref=%s AND kind='opt-out' AND status='pending'
        """, (self.account,)).fetchall()
        for key, cid, awb, count, due in rows:
            if due and due > now():
                self.queue.schedule(self.secret, due)
            else:
                self._sync(key, cid, awb, count)

        # A crash can interrupt a booking while STOP is committing. Only read it back.
        interrupted = self.db.execute("""
            SELECT a.idempotency_key, a.kind FROM ndr.actions a
            JOIN ndr.shipments s USING (account_ref,awb)
            JOIN ndr.opt_outs o USING (account_ref,customer_ref)
            WHERE a.account_ref=%s AND a.kind IN ('reattempt','address') AND a.status='pending'
        """, (self.account,)).fetchall()
        for key, kind in interrupted:
            writer = AddressUpdates if kind == "address" else Reattempts
            writer(self.db, self.client).resume(key, verify_only=True)


class RetryQueue:
    """Keep the earliest wake-up per account in RAM. Postgres owns the durable work."""
    def __init__(self, *, google_dns=False):
        self.google_dns = google_dns
        self.deadlines = {}
        self.signal = Condition()
        self.closed = False

    def schedule(self, secret, due):
        with self.signal:
            self.deadlines[secret] = min(due, self.deadlines.get(secret, due))
            self.signal.notify()

    def run_due(self):
        with self.signal:
            if not self.deadlines:
                return False
            secret = min(self.deadlines, key=self.deadlines.get)
            if self.deadlines[secret] > now():
                return False
            del self.deadlines[secret]
        try:
            with connect_database(google_dns=self.google_dns) as db, TMSClient(secret) as client:
                OptOuts(db, client, secret, self).recover()
        except (SystemExit, psycopg.Error, TMSError, ValueError):
            self.schedule(secret, now() + timedelta(minutes=1))
        return True

    def run(self):
        while True:
            with self.signal:
                if self.closed:
                    return
                due = min(self.deadlines.values(), default=None)
                if due is None:
                    self.signal.wait()
                    continue
                delay = (due - now()).total_seconds()
                if delay > 0:
                    self.signal.wait(timeout=delay)
                    continue
            self.run_due()

    def close(self):
        with self.signal:
            self.closed = True
            self.signal.notify()
