"""Flagged judge endpoints for confirmed delivery changes and STOP."""
from datetime import datetime, timezone
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, field_validator
import psycopg

from conversations import Conversations
from database import connect_database
from opt_out import OptOuts
from orchestrator import respond, start_chat
from poll_ndrs import Report
from tms_client import TMSClient, TMSError


router = APIRouter(prefix="/api/eval/conversations")


class Start(BaseModel):
    awb: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$", repr=False)
    tms_api_key: SecretStr = Field(min_length=1, repr=False)


class Reply(BaseModel):
    text: str = Field(min_length=1, max_length=4000, repr=False)

    @field_validator("text")
    @classmethod
    def require_content(cls, value):
        if not value.strip():
            raise ValueError("Empty message")
        if "\x00" in value:
            raise ValueError("Invalid message")
        value.encode("utf-8")  # Reject invalid Unicode before saving text in Postgres.
        return value


class Message(BaseModel):
    text: str = Field(min_length=1, repr=False)


class Replies(BaseModel):
    messages: list[Message]


class Started(Replies):
    conversation_id: UUID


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


def latest_report(client, secret, awb):
    """The same parcel can have more than one attempt. Query only this AWB."""
    latest = None
    row = None
    for page in client.ndr_pages(awb=awb):
        for candidate in page:
            if str(candidate.get("status", "")).casefold() == "closed":
                continue
            report = Report.from_tms(candidate, secret)
            if latest is None or (report.attempted_at, report.attempt_no) > (latest.attempted_at, latest.attempt_no):
                latest, row = report, candidate
    return latest, row


@router.post("", response_model=Started)
def start(body: Start, request: Request):
    state = request.app.state
    secret = body.tms_api_key.get_secret_value()
    try:
        with TMSClient(secret) as client:
            account = client.account_ref
            report, row = latest_report(client, secret, body.awb)
            with database(state) as db:
                if account not in state.accounts:
                    OptOuts(db, client, secret, state.retries).recover()
                    state.accounts.add(account)
                result = start_chat(Conversations(db, account), client, body.awb, report, row, state.outreach)
                if result is None:
                    raise HTTPException(404, "No open report.")
                cid, opening = result
                state.sessions[cid] = secret
                return {"conversation_id": str(cid), **messages(opening)}
    except (SystemExit, psycopg.Error, TMSError, KeyError, TypeError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not open the conversation."}, status_code=503)


@router.post("/{id}/messages", response_model=Replies)
def reply(id: UUID, body: Reply, request: Request):
    received_at = datetime.now(timezone.utc)
    state = request.app.state
    secret = state.sessions.get(id)
    if not secret:
        raise HTTPException(404, "Restart the conversation with its key.")
    try:
        with (TMSClient(secret) as client, database(state) as db,
              incoming(db, client.account_ref, id, state.outreach) as chat):
            opt_outs = OptOuts(db, client, secret, state.retries, state.outreach)
            return messages(respond(chat, client, opt_outs, id, body.text,
                                    received_at=received_at, model=state.model))
    except (SystemExit, psycopg.Error, TMSError, ValueError, LookupError):
        return JSONResponse({"detail": "Could not process the message."}, status_code=503)
