"""Account-scoped memory for web chat. Normal history selects masked text only."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from brand_policy import policy_for
from intents import interpret_reply
from openings import GREETINGS, opening_message
from privacy import protect
from scheduling import ScheduleStep, schedule_step


@dataclass(frozen=True)
class Conversation:
    id: UUID
    reason_code: str
    language: str | None
    state: str
    operator_id: str | None
    blocked: bool
    draft: dict = field(repr=False)
    proposal_version: int
    contacted_at: datetime | None
    reminder_due_at: datetime | None
    handoff_due_at: datetime | None
    brand: str = ""

    @property
    def agent_can_reply(self) -> bool:
        return (
            self.state in ("waiting", "confirming")
            and self.operator_id is None
            and not self.blocked
        )


@dataclass(frozen=True)
class Message:
    id: int
    sender: str
    kind: str
    masked_text: str
    created_at: datetime
    operator_text: str | None = field(default=None, repr=False)


class Conversations:
    def __init__(self, db: psycopg.Connection, account_ref: str):
        self.db = db
        self.account = account_ref
        self.reply_recorded = False

    def get(self, conversation_id: UUID, *, lock: bool = False) -> Conversation:
        query = """
            SELECT c.id, c.reason_code, c.language, c.state, c.operator_id,
                   EXISTS (SELECT 1 FROM ndr.opt_outs o
                           WHERE o.account_ref = s.account_ref AND o.customer_ref = s.customer_ref) AS blocked,
                   c.draft, c.proposal_version, c.contacted_at, c.reminder_due_at, c.handoff_due_at, s.brand
            FROM ndr.conversations c JOIN ndr.shipments s USING (account_ref, awb)
            WHERE c.account_ref = %s AND c.id = %s
        """
        if lock:
            query += " FOR UPDATE OF c"
        with self.db.cursor(row_factory=class_row(Conversation)) as cursor:
            case = cursor.execute(query, (self.account, conversation_id)).fetchone()
        if case is None:
            raise LookupError("Unknown conversation.")
        return case

    def history(self, conversation_id: UUID, *, show_operator: bool = False) -> list[Message]:
        with self.db.cursor(row_factory=class_row(Message)) as cursor:
            return cursor.execute("""
                SELECT m.id, m.sender, m.kind, m.masked_text, m.created_at,
                    CASE WHEN %s AND m.sender='operator' THEN m.operator_text END AS operator_text
                FROM ndr.messages m JOIN ndr.conversations c ON c.id = m.conversation_id
                WHERE c.account_ref = %s AND c.id = %s ORDER BY m.id
            """, (show_operator, self.account, conversation_id)).fetchall()

    def _event(self, conversation_id, code):
        self.db.execute("""
            INSERT INTO ndr.timeline_events (conversation_id, event_code) VALUES (%s, %s)
        """, (conversation_id, code))

    def start(self, ndr_id: str, *, courier_remark: str | None = None,
              initial_draft: dict | None = None) -> tuple[UUID, str | None]:
        """Return the saved case ID and only a newly created greeting."""
        with self.db.transaction():
            row = self.db.execute("""
                SELECT id FROM ndr.conversations WHERE account_ref = %s AND ndr_id = %s
            """, (self.account, ndr_id)).fetchone()
            if row is None:
                raise LookupError("Unknown report.")
            case = self.get(row[0], lock=True)
            if case.state != "new" or case.operator_id is not None or case.blocked:
                return case.id, None

            text = opening_message(case.reason_code, case.language, courier_remark, brand=case.brand)
            language = policy_for(case.brand).language(case.language) if case.language else None
            if text is None:
                self.db.execute("UPDATE ndr.conversations SET state = 'handoff' WHERE id = %s", (case.id,))
                self._event(case.id, "unknown_reason_handoff")
                return case.id, None

            self.db.execute("""
                INSERT INTO ndr.messages (conversation_id, sender, kind, masked_text)
                VALUES (%s, 'agent', 'opening', %s)
            """, (case.id, text))
            self.db.execute("""
                UPDATE ndr.conversations
                SET state = 'waiting', contacted_at = now(), draft = %s, language = %s,
                    reminder_due_at = now() + interval '30 minutes',
                    handoff_due_at = now() + interval '60 minutes'
                WHERE id = %s
            """, (Jsonb(initial_draft or {}), language, case.id))
            self._event(case.id, "opening_created")
            return case.id, text

    def record_reply(
        self, conversation_id: UUID, *, masked_text: str, language: str | None = None,
        raw_text: str | None = None,
    ) -> int | None:
        """Save a normal customer reply after safety checks. None keeps the current language."""
        if not masked_text.strip() or (language is not None and language not in GREETINGS):
            raise ValueError("Invalid reply or language.")
        with self.db.transaction():
            case = self.get(conversation_id, lock=True)
            if case.blocked or case.state in ("new", "closed", "resolved"):
                return None
            message_id = self.db.execute("""
                INSERT INTO ndr.messages (conversation_id, sender, masked_text, raw_text)
                VALUES (%s, 'customer', %s, %s) RETURNING id
            """, (case.id, masked_text, raw_text)).fetchone()[0]
            self.db.execute("""
                UPDATE ndr.conversations SET language = COALESCE(%s, language),
                    reminder_due_at = NULL, handoff_due_at = NULL
                WHERE id = %s
            """, (language, case.id))
            self._event(case.id, "customer_replied")
            self.reply_recorded = True
            return message_id

    def schedule_turn(self, conversation_id: UUID, text: str, *, received_at: datetime,
                      expected_version: int | None = None, raw_text: str | None = None,
                      suggestion: str | None = None) -> ScheduleStep | None:
        """Save one scheduling turn atomically. The caller handles STOP and other flows."""
        with self.db.transaction():
            case = self.get(conversation_id, lock=True)
            if suggestion is not None and (case.proposal_version != expected_version or not case.agent_can_reply):
                return None
            # A correction may have reached the database while this yes waited for the lock.
            step = schedule_step(case, suggestion or text, received_at=received_at, expected_version=expected_version,
                                 language=(interpret_reply(text).language or case.language) if suggestion else None)
            if step is None:
                # Switching to another flow must disarm the old confirmation. STOP
                # has its own transaction that clears all drafts for the customer.
                if (case.agent_can_reply and case.draft.get("kind") in ("reattempt", "address", "payment-mode", "rto")
                        and interpret_reply(text).kind != "opt_out"):
                    self.db.execute("""
                        UPDATE ndr.conversations SET state='waiting', draft='{}',
                            proposal_version=proposal_version+1 WHERE id=%s
                    """, (case.id,))
                    previous = case.draft["kind"]
                    self._event(case.id, "slot_proposal_withdrawn" if previous == "reattempt"
                                else previous + "_proposal_withdrawn")
                return None
            awb = self.db.execute("SELECT awb FROM ndr.conversations WHERE id=%s", (case.id,)).fetchone()[0]
            safe = protect(text, awb=awb, address_context=case.reason_code == "ADDRESS_ISSUE")
            turn = self.record_reply(case.id, masked_text=safe.history, language=step.language, raw_text=raw_text)
            if turn is None:
                return None
            self.db.execute("""
                UPDATE ndr.conversations SET draft=%s, state=%s, proposal_version=%s
                WHERE id=%s AND account_ref=%s
            """, (Jsonb(step.draft), step.state, step.version, case.id, self.account))
            if step.question:
                if not self.record_question(case.id, reply_to=turn, masked_text=step.question):
                    raise RuntimeError("Scheduling question could not be saved.")
                self._event(case.id, "reattempt_proposed" if step.state == "confirming" else "slot_details_requested")
            else:
                self._event(case.id, "slot_confirmation_received")
            return step

    def record_question(self, conversation_id: UUID, *, reply_to: int, masked_text: str) -> bool:
        """Discard stale agent output if the customer or desk has moved the chat forward."""
        if not masked_text.strip():
            raise ValueError("Empty question.")
        with self.db.transaction():
            case = self.get(conversation_id, lock=True)
            if not case.agent_can_reply:
                return False
            latest = self.db.execute("""
                SELECT id, sender FROM ndr.messages
                WHERE conversation_id = %s ORDER BY id DESC LIMIT 1
            """, (case.id,)).fetchone()
            if latest != (reply_to, "customer"):
                return False
            self.db.execute("""
                INSERT INTO ndr.messages (conversation_id, sender, masked_text)
                VALUES (%s, 'agent', %s)
            """, (case.id, masked_text))
            self._event(case.id, "agent_asked")
            return True

    def record_outreach(self, conversation_id: UUID, *, sender: str, masked_text: str,
                        operator_text: str | None = None) -> bool:
        """Final check for a desk reply or a due reminder, under the same lock as STOP."""
        if (sender not in ("operator", "agent") or not masked_text.strip()
                or (operator_text is not None and sender != "operator")):
            raise ValueError("Invalid outreach.")
        with self.db.transaction():
            case = self.get(conversation_id, lock=True)
            if case.blocked or case.state in ("closed", "resolved"):
                return False
            if sender == "operator":
                if case.operator_id is None:
                    return False
                kind = "chat"
            else:
                if not case.agent_can_reply or case.state != "waiting" or case.reminder_due_at is None:
                    return False
                due = self.db.execute("""
                    UPDATE ndr.conversations SET reminder_due_at = NULL
                    WHERE id = %s AND reminder_due_at <= now()
                      AND (handoff_due_at IS NULL OR handoff_due_at > now()) RETURNING id
                """, (case.id,)).fetchone()
                if not due:
                    return False
                kind = "reminder"
            sent = self.db.execute("""
                INSERT INTO ndr.messages (conversation_id, sender, kind, masked_text, operator_text)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id
            """, (case.id, sender, kind, masked_text, operator_text)).fetchone()
            if sent:
                if sender == "operator" and case.contacted_at is None:
                    self.db.execute("UPDATE ndr.conversations SET contacted_at = now() WHERE id = %s", (case.id,))
                self._event(case.id, "reminder_sent" if kind == "reminder" else "operator_replied")
            return bool(sent)
