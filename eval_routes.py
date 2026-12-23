"""Flagged judge endpoints. Only the STOP flow can change a shipment at this stage."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
import psycopg

from conversations import Conversations
from database import connect_database
from intents import interpret_reply
from opt_out import OptOuts
from poll_ndrs import Report, save_reports
from privacy import protect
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


@router.post("")
def start(body: Start, request: Request):
    state = request.app.state
    secret = body.tms_api_key.get_secret_value()
    try:
        with TMSClient(secret) as client:
            account = client.account_ref
            report = next((Report.from_tms(row, secret)
                           for page in client.ndr_pages(awb=body.awb) for row in page), None)
            with database(state) as db:
                if report:
                    save_reports(db, account, [report])
                else:
                    # An opt-out may have closed the NDR since the last connection.
                    saved = db.execute("""
                        SELECT c.id FROM ndr.conversations c
                        JOIN ndr.shipments s USING (account_ref,awb)
                        JOIN ndr.opt_outs o USING (account_ref,customer_ref)
                        WHERE c.account_ref=%s AND c.awb=%s ORDER BY attempted_at DESC LIMIT 1
                    """, (account, body.awb)).fetchone()
                    if not saved:
                        raise HTTPException(404, "No open report.")
                if account not in state.accounts:
                    OptOuts(db, client, secret, state.retries).recover()
                    state.accounts.add(account)
                if report:
                    cid, opening = Conversations(db, account).start(report.ndr_id)
                else:
                    cid, opening = saved[0], None
                state.sessions[cid] = secret
                return {"conversation_id": str(cid), **messages(opening)}
    except (SystemExit, psycopg.Error, TMSError, KeyError, TypeError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not open the conversation."}, status_code=503)


@router.post("/{id}/messages")
def reply(id: UUID, body: Reply, request: Request):
    state = request.app.state
    secret = state.sessions.get(id)
    if not secret:
        raise HTTPException(404, "Restart the conversation with its key.")
    try:
        with TMSClient(secret) as client, database(state) as db:
            chat = Conversations(db, client.account_ref)
            case = chat.get(id)
            if case.blocked:
                return messages()
            intent = interpret_reply(body.text)
            if intent.kind == "opt_out":
                ack = OptOuts(db, client, secret, state.retries).stop(id, intent.language)
                return messages(ack)

            # No provider calls. Never put raw text in history, logs or the response.
            awb = db.execute("SELECT awb FROM ndr.conversations WHERE id=%s", (id,)).fetchone()[0]
            protected = protect(body.text, awb=awb,
                                address_context=case.reason_code == "ADDRESS_ISSUE"
                                or intent.kind == "address_update")
            turn = chat.record_reply(id, masked_text=protected.history, language=intent.language)
            question = HELP.get(intent.language or case.language, HELP["en"])
            if turn and chat.record_question(id, reply_to=turn, masked_text=question):
                return messages(question)
            return messages()
    except (SystemExit, psycopg.Error, TMSError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not process the message."}, status_code=503)
