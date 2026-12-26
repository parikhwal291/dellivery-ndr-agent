"""Persist confirmed changes before sending and verify them against the shipment."""

from threading import Lock
from time import sleep
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from brand_policy import policy_for
from tms_client import (
    MAX_ATTEMPTS, TMSClient, TMSError, TMSRejected, WriteUnverified,
    check_delivery_window, validate_action,
)


# Serialize duplicate confirmations in our single web process. The saved key
# also protects against a replay from another process or after a restart.
_locks = [Lock() for _ in range(64)]


class BookingConflict(Exception):
    """The proposal is stale, blocked or belongs to another account."""


def _event(db, conversation_id, code):
    db.execute("""
        INSERT INTO ndr.timeline_events (conversation_id, event_code) VALUES (%s, %s)
    """, (conversation_id, code))


class ConfirmedWrite:
    kind: str

    def __init__(self, db: psycopg.Connection, client: TMSClient):
        self.db = db
        self.client = client
        self.account = client.account_ref

    def _case(self, conversation_id):
        row = self.db.execute("""
            SELECT c.awb, c.state, c.proposal_version, c.draft, c.operator_id,
                   EXISTS (SELECT 1 FROM ndr.opt_outs o
                           WHERE o.account_ref = s.account_ref AND o.customer_ref = s.customer_ref), s.brand
            FROM ndr.conversations c JOIN ndr.shipments s USING (account_ref, awb)
            WHERE c.account_ref = %s AND c.id = %s FOR UPDATE OF c, s
        """, (self.account, conversation_id)).fetchone()
        if not row:
            raise BookingConflict("Unknown conversation.")
        return row

    def _check_shipment(self, shipment, body):
        """Return a terminal status, or None if a write may still be needed."""
        raise NotImplementedError

    def confirm(self, conversation_id, version: int) -> str:
        """Call only after explicit confirmation of this exact proposal version."""
        self._require_idle_connection()
        with self.db.transaction():
            awb, state, current, draft, operator, blocked, brand = self._case(conversation_id)
            if current != version:
                raise BookingConflict("The customer needs to confirm the latest proposal.")
            existing = self.db.execute("""
                SELECT idempotency_key FROM ndr.actions
                WHERE conversation_id = %s AND proposal_version = %s AND kind = %s
            """, (conversation_id, version, self.kind)).fetchone()
            if existing:
                key = existing[0]
            else:
                if (state != "confirming" or blocked or operator or not policy_for(brand).allows(self.kind)
                        or draft.get("kind") != self.kind):
                    raise BookingConflict("Confirmation does not match an active proposal.")
                body = draft["body"]
                delivery_date = validate_action(self.kind, body)
                if delivery_date is not None:
                    check_delivery_window(delivery_date)
                saved = self.db.execute("""
                    INSERT INTO ndr.actions
                        (conversation_id, account_ref, awb, proposal_version, kind, request_body)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING RETURNING idempotency_key
                """, (conversation_id, self.account, awb, version, self.kind, Jsonb(body))).fetchone()
                if not saved:
                    raise BookingConflict("Another change needs verification first.")
                key = saved[0]
                self.db.execute("""
                    UPDATE ndr.conversations SET state = 'pending', reminder_due_at = NULL,
                        handoff_due_at = NULL WHERE id = %s
                """, (conversation_id,))
                _event(self.db, conversation_id, f"{self.kind}_confirmed")
        # The transaction above must be committed before the first POST.
        return self.resume(key)

    def _require_idle_connection(self):
        if not self.db.autocommit or self.db.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise RuntimeError("Booking requires its own connection outside any transaction.")

    def _begin_attempt(self, key, conversation_id, count, *, replay=False):
        with self.db.transaction():
            _, state, _, _, operator, blocked, brand = self._case(conversation_id)
            if blocked or operator or state != "pending" or not policy_for(brand).allows(self.kind):
                raise BookingConflict("Automatic booking paused for this case.")
            if replay:
                return
            claimed = self.db.execute("""
                UPDATE ndr.actions SET attempt_count = attempt_count + 1
                WHERE idempotency_key = %s AND attempt_count = %s
                  AND status IN ('pending', 'unverified')
            """, (key, count))
            if not claimed.rowcount:
                raise BookingConflict("Another worker has already handled this attempt.")
            _event(self.db, conversation_id, f"{self.kind}_send_started")

    def _finish(self, key, conversation_id, status):
        with self.db.transaction():
            result = self.db.execute("""
                UPDATE ndr.actions SET status = %s
                WHERE idempotency_key = %s AND status IN ('pending', 'unverified')
                RETURNING status
            """, (status, key)).fetchone()
            if not result:
                return self.db.execute(
                    "SELECT status FROM ndr.actions WHERE idempotency_key = %s", (key,)
                ).fetchone()[0]
            if status == "succeeded":
                self.db.execute("""
                    UPDATE ndr.conversations SET state = 'resolved', resolved_at = now(), draft = '{}'
                    WHERE id = %s AND state = 'pending'
                """, (conversation_id,))
            elif status == "rejected":
                self.db.execute("""
                    UPDATE ndr.conversations SET state = 'waiting', draft = '{}'
                    WHERE id = %s AND state = 'pending'
                """, (conversation_id,))
            _event(self.db, conversation_id, f"{self.kind}_{status}")
        return status

    def resume(self, key: UUID, *, verify_only=False) -> str:
        """Recover a durable action using the same credentials, body and key."""
        self._require_idle_connection()
        with _locks[hash(key) % len(_locks)]:
            row = self.db.execute("""
                SELECT conversation_id, awb, request_body, status, attempt_count
                FROM ndr.actions
                WHERE account_ref = %s AND idempotency_key = %s AND kind = %s
            """, (self.account, key, self.kind)).fetchone()
            if not row:
                raise BookingConflict("Unknown booking.")
            conversation_id, awb, body, status, count = row
            if status in ("succeeded", "rejected"):
                return status
            # An unresolved result is for verification only. A repeated "yes"
            # must never turn a previously acknowledged request into a new POST.
            verify_only = verify_only or (status == "unverified" and count > 0)
            outcome = self._send(key, conversation_id, awb, body, count, verify_only)
            if outcome == status:
                return outcome
            return self._finish(key, conversation_id, outcome)

    def _send(self, key, conversation_id, awb, body, count, verify_only):
        # Read first, including after a crash between the POST and the local commit.
        while True:
            try:
                shipment = self.client.shipment(awb)
            except TMSError:
                return "unverified"
            result = self._check_shipment(shipment, body)
            if result:
                return result
            if (verify_only or count >= MAX_ATTEMPTS or shipment.get("status") != "NDR"
                    or shipment.get("opted_out") is not False):
                return "unverified"

            # Recheck consent after each rate-limit wait, including HTTP 429 retries.
            started = False

            def before_send():
                nonlocal started, count
                self._begin_attempt(key, conversation_id, count, replay=started)
                if not started:
                    count += 1
                    started = True

            try:
                self.client.write_action(awb, self.kind, body, idempotency_key=str(key),
                                         before_send=before_send)
            except BookingConflict:
                verify_only = True
                continue
            except WriteUnverified:
                if count < MAX_ATTEMPTS:
                    sleep(2 ** (count - 1))
                continue
            except (TMSRejected, ValueError):
                return "rejected" if count == 1 else "unverified"
            except TMSError:
                return "unverified"
            # A positive response still needs a shipment read-back. Never send
            # a second POST just because the successful update isn't visible yet.
            verify_only = True


class Reattempts(ConfirmedWrite):
    kind = "reattempt"

    def propose(self, conversation_id, date: str, slot: str) -> int:
        """Return the version to show to the customer. This only saves a draft."""
        body = {"date": date, "slot": slot, "note": "Customer confirmed delivery slot"}
        check_delivery_window(validate_action("reattempt", body))
        draft = {"kind": "reattempt", "body": body}
        with self.db.transaction():
            _, state, version, previous, operator, blocked, _ = self._case(conversation_id)
            if blocked or operator or state not in ("new", "waiting", "confirming"):
                raise BookingConflict("This case cannot accept a new proposal.")
            if state == "confirming" and previous == draft:
                return version
            self.db.execute("""
                UPDATE ndr.conversations
                SET proposal_version = proposal_version + 1, draft = %s, state = 'confirming'
                WHERE id = %s
            """, (Jsonb(draft), conversation_id))
            _event(self.db, conversation_id, "reattempt_proposed")
            return version + 1

    def _check_shipment(self, shipment, body):
        if "next_attempt" not in shipment:
            return "unverified"
        booked = shipment["next_attempt"]
        if booked is not None:
            scheduled = any(
                isinstance(event, dict) and event.get("event") == "REATTEMPT_SCHEDULED"
                for event in shipment["timeline"]
            )
            if scheduled and isinstance(booked, dict) and all(
                booked.get(k) == body[k] for k in ("date", "slot")
            ):
                return "succeeded"
            return "unverified"
        return None


class AddressUpdates(ConfirmedWrite):
    kind = "address"

    def _check_shipment(self, shipment, body):
        address = shipment.get("address")
        if not isinstance(address, dict):
            return "unverified"
        if all(str(address.get(k, "")).strip() == value for k, value in body.items()):
            return "succeeded"
        return None


class PaymentChanges(ConfirmedWrite):
    kind = "payment-mode"

    def _check_shipment(self, shipment, body):
        # Payment mode is separate from whether any money has been received.
        mode = str(shipment.get("payment_mode", "")).casefold()
        if mode == "prepaid":
            return "succeeded"
        if mode != "cod":
            return "unverified"
        return None


class Returns(ConfirmedWrite):
    kind = "rto"

    def _check_shipment(self, shipment, body):
        if shipment.get("status") in ("RTO", "RTO_INITIATED", "RTO_CONFIRMED"):
            return "succeeded"
        return None


WRITERS = {writer.kind: writer for writer in (Reattempts, AddressUpdates, PaymentChanges, Returns)}
