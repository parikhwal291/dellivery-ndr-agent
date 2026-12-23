"""Flagged judge endpoints for confirmed delivery changes and STOP."""
from datetime import datetime, timezone
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
import psycopg

from address_flow import address_step, initial_address, save_address_turn
from booking_flow import booking_result
from conversations import Conversations
from database import connect_database
from intents import interpret_reply
from opt_out import OptOuts
from payment_returns import choice_step, save_choice
from poll_ndrs import Report, save_reports
from privacy import protect
from safety_flow import safety_kind, safety_reply
from tms_client import TMSClient, TMSError


router = APIRouter(prefix="/api/eval/conversations")
HELP = {
    "en": "Which delivery detail would you like to change?",
    "hi": "आप डिलीवरी में क्या बदलना चाहते हैं?",
    "hinglish": "Aap delivery mein kya badalna chahenge?",
    "ta": "டெலிவரியில் எதை மாற்ற விரும்புகிறீர்கள்?",
}


class Start(BaseModel):
    awb: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$", repr=False)
    tms_api_key: SecretStr


class Reply(BaseModel):
    text: str = Field(min_length=1, max_length=4000, repr=False)


def messages(text=None):
    return {"messages": [{"text": text}] if text else []}


def database(state):
    return connect_database(google_dns=state.retries.google_dns)


@contextmanager
def incoming(db, account, cid, outreach):
    chat = Conversations(db, account)
    yield chat
    # Cancel the in-memory wake-up only after the turn transaction commits.
    if chat.reply_recorded:
        outreach.cancel((account, cid))


@router.post("")
def start(body: Start, request: Request):
    state = request.app.state
    secret = body.tms_api_key.get_secret_value()
    try:
        with TMSClient(secret) as client:
            account = client.account_ref
            row = next((row for page in client.ndr_pages(awb=body.awb) for row in page), None)
            report = Report.from_tms(row, secret) if row else None
            with database(state) as db:
                if report:
                    save_reports(db, account, [report])
                else:
                    # The TMS can close the report before the app receives a write result.
                    saved = db.execute("""
                        SELECT c.id FROM ndr.conversations c
                        JOIN ndr.shipments s USING (account_ref,awb)
                        LEFT JOIN ndr.opt_outs o USING (account_ref,customer_ref)
                        WHERE c.account_ref=%s AND c.awb=%s
                          AND (o.customer_ref IS NOT NULL OR c.state IN ('pending','resolved'))
                        ORDER BY attempted_at DESC LIMIT 1
                    """, (account, body.awb)).fetchone()
                    if not saved:
                        raise HTTPException(404, "No open report.")
                if account not in state.accounts:
                    OptOuts(db, client, secret, state.retries).recover()
                    state.accounts.add(account)
                chat = Conversations(db, account)
                if report:
                    cid, opening = chat.start(report.ndr_id, courier_remark=row.get("courier_remark"),
                                              initial_draft=initial_address(row))
                else:
                    cid, opening = saved[0], None
                case = chat.get(cid)
                if case.agent_can_reply and case.reminder_due_at:
                    state.outreach.schedule((account, cid), case.reminder_due_at)
                if not opening:
                    opening = booking_result(chat, client, case, reconnect=True)
                state.sessions[cid] = secret
                return {"conversation_id": str(cid), **messages(opening)}
    except (SystemExit, psycopg.Error, TMSError, KeyError, TypeError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not open the conversation."}, status_code=503)


@router.post("/{id}/messages")
def reply(id: UUID, body: Reply, request: Request):
    received_at = datetime.now(timezone.utc)
    state = request.app.state
    secret = state.sessions.get(id)
    if not secret:
        raise HTTPException(404, "Restart the conversation with its key.")
    try:
        with (TMSClient(secret) as client, database(state) as db,
              incoming(db, client.account_ref, id, state.outreach) as chat):
            case = chat.get(id)
            if case.blocked:
                return messages()
            intent = interpret_reply(body.text)
            if intent.kind == "opt_out":
                ack = OptOuts(db, client, secret, state.retries, state.outreach).stop(id, intent.language)
                return messages(ack)

            if case.agent_can_reply:
                kind = safety_kind(case, intent, body.text)
                if kind:
                    return messages(safety_reply(chat, case, intent.language, kind))
                choice = choice_step(case, body.text, intent)
                if choice is not None:
                    if not save_choice(chat, case, choice):
                        return messages()
                    if choice.question:
                        return messages(choice.question)
                    return messages(booking_result(chat, client, case, confirmed_version=case.proposal_version))

                address = address_step(case, body.text, client.serviceable)
                if address is not None:
                    if not save_address_turn(chat, case, address):
                        return messages()
                    if address.question:
                        return messages(address.question)
                    return messages(booking_result(chat, client, case, confirmed_version=case.proposal_version))

                step = chat.schedule_turn(id, body.text, received_at=received_at,
                                          expected_version=case.proposal_version)
                if step is not None:
                    if step.confirmed_version is None:
                        return messages(step.question)
                    return messages(booking_result(chat, client, case, confirmed_version=step.confirmed_version))

            # No provider calls. Never put raw text in history, logs or the response.
            awb = db.execute("SELECT awb FROM ndr.conversations WHERE id=%s", (id,)).fetchone()[0]
            protected = protect(body.text, awb=awb,
                                address_context=case.reason_code == "ADDRESS_ISSUE"
                                or intent.kind == "address_update")
            turn = chat.record_reply(id, masked_text=protected.history, language=intent.language)
            if turn and case.state == "pending":
                return messages(booking_result(chat, client, case))
            question = HELP.get(intent.language or case.language, HELP["en"])
            if turn and chat.record_question(id, reply_to=turn, masked_text=question):
                return messages(question)
            return messages()
    except (SystemExit, psycopg.Error, TMSError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not process the message."}, status_code=503)
