"""Customer sessions are separate from the judge routes. No TMS key in the browser."""
from collections import deque
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from pathlib import Path
import secrets
from threading import Lock
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
import psycopg

from address_flow import FIELDS, PROMPTS
from brand_policy import DEMO_BRANDS, policy_for
from conversations import Conversations
from eval_routes import Reply, database, latest_report
from intents import interpret_reply
from openings import GREETINGS, QUESTIONS, delivery_dates, opening_message
from opt_out import OptOuts
from orchestrator import respond, start_chat
from poll_ndrs import Report, configured_api_key
from safety_flow import QUESTIONS as TIMING_QUESTIONS
from tms_client import IST, TMSClient, TMSError, validate_action

router = APIRouter()
WEB = Path(__file__).parent / "web"
TTL = 24 * 3600
_starts = deque()
_lock = Lock()
DEMO_REMARK = "pincode mismatch"


@contextmanager
def session_db(state):
    # The shared command-line connection helper uses SystemExit for setup errors.
    try:
        with database(state) as db:
            yield db
    except SystemExit:
        raise HTTPException(503, "Chat temporarily unavailable.") from None


async def safe_response(request, call_next):
    try:
        response = await call_next(request)
    except (SystemExit, psycopg.Error, TMSError, LookupError, ValueError, TypeError):
        response = JSONResponse({"detail": "Chat temporarily unavailable."}, status_code=503)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/", include_in_schema=False)
def home():
    return FileResponse(WEB / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    })


def private_token(cid: UUID, key: str):
    """Only trusted server code issues a link to an existing case."""
    payload = f"private.{cid.hex}.{int(time.time()) + TTL}"
    signature = hmac.digest(key.encode(), payload.encode(), "sha256").hex()
    return payload + "." + signature


def access(token):
    if not token or not token.isascii() or len(token) > 200:
        raise HTTPException(403)
    try:
        if token.startswith("demo.") and len(token) == 48:
            return "demo:" + sha256(token.encode()).hexdigest(), None, None
        kind, case, expiry, signature = token.split(".")
        if kind != "private" or int(expiry) <= time.time():
            raise ValueError
        key = configured_api_key()
        expected = hmac.digest(key.encode(), token.rsplit(".", 1)[0].encode(), "sha256").hex()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        return sha256(key.encode()).hexdigest(), UUID(hex=case), key
    except (ValueError, SystemExit):
        raise HTTPException(403) from None


class DemoParcel:
    """No network transport. A new simulated shipment is scoped to one demo chat."""
    def __init__(self, account):
        self.account_ref = account
        self.data = dict(status="NDR", timeline=[], next_attempt=None, payment_mode="cod",
                         opted_out=False, address={})

    def serviceable(self, pincode):
        return pincode != "111111" and len(pincode) == 6 and pincode.isdigit()

    def shipment(self, awb):
        return self.data

    def write_action(self, awb, kind, payload, *, idempotency_key, before_send=None):
        validate_action(kind, payload)
        if before_send:
            before_send()
        if kind == "reattempt":
            self.data["next_attempt"] = payload
            self.data["timeline"].append({"event": "REATTEMPT_SCHEDULED"})
        elif kind == "address":
            self.data["address"] = payload
        elif kind == "payment-mode":
            self.data["payment_mode"] = "prepaid"
        elif kind == "rto":
            self.data["status"] = "RTO"
        elif kind == "opt-out":
            self.data["opted_out"] = True
        return {"ok": True}


class Demo(BaseModel):
    reason: str
    language: str
    brand: Literal["friendly", "formal"] = "friendly"


class Turn(Reply):
    version: int = Field(ge=0)


def dates():
    return [day.strftime("%d/%m") for day in delivery_dates(datetime.now(IST).date())]


@router.get("/api/chat/preview")
def preview(reason: str, language: str, brand: Literal["friendly", "formal"] = "friendly"):
    if reason not in QUESTIONS or language not in GREETINGS:
        raise HTTPException(400)
    demo_brand = DEMO_BRANDS[brand]
    policy = policy_for(demo_brand)
    return {"opening": opening_message(reason, language, DEMO_REMARK, brand=demo_brand), "dates": dates(),
            "language": policy.language(language), "languages": policy.languages, "prepaid": policy.prepaid}


def snapshot(chat, cid):
    with chat.db.transaction():
        case = chat.get(cid, lock=True)
        history = chat.history(cid, show_operator=True)
    items = [{"id": str(m.id), "sender": m.sender, "text": m.operator_text or m.masked_text,
              "time": m.created_at.isoformat()} for m in history]
    policy = policy_for(case.brand)
    lang = policy.language(case.language)
    draft = case.draft
    # A masked address in the database must never become a blind confirmation.
    if (case.agent_can_reply and case.state == "confirming" and draft.get("kind") == "address"
            and items and items[-1]["text"] == "[ADDRESS CONFIRMATION]"):
        address = ", ".join(draft["body"][field] for field in FIELDS)
        items[-1]["text"] = PROMPTS[lang]["confirm"].format(address=address)
    body = draft.get("body", {})
    timing = bool(items and items[-1]["sender"] == "agent" and any(
        items[-1]["text"] == question[lang] for question in TIMING_QUESTIONS.values()))
    return dict(messages=items, language=lang, reason=case.reason_code, dates=dates(),
                state="blocked" if case.blocked else case.state, version=case.proposal_version,
                languages=policy.languages, prepaid=policy.prepaid,
                brand="formal" if case.brand == DEMO_BRANDS["formal"] else "friendly",
                topic="reattempt" if timing else draft.get("kind"),
                needs_slot=bool(body.get("date") and not body.get("slot")),
                next_check=case.reminder_due_at or case.handoff_due_at)


@router.post("/api/chat/demo")
def demo(body: Demo, request: Request):
    if body.reason not in QUESTIONS or body.language not in GREETINGS:
        raise HTTPException(400)
    with _lock:
        now = time.monotonic()
        while _starts and now - _starts[0] >= 60:
            _starts.popleft()
        if len(_starts) >= 12:
            raise HTTPException(429)
        _starts.append(now)
    token = "demo." + secrets.token_urlsafe(32)
    account, _, _ = access(token)
    brand = DEMO_BRANDS[body.brand]
    report = Report("demo", "demo", brand, "fictional", body.reason, 1,
                    datetime.now(timezone.utc), body.language)
    row = {"reason_code": body.reason, "courier_remark": DEMO_REMARK,
           "address": {"line1": "8 Example Street", "city": "Chennai", "landmark": "Demo Park"}}
    with session_db(request.app.state) as db:
        chat = Conversations(db, account)
        cid, _ = start_chat(chat, DemoParcel(account), "demo", report, row, request.app.state.outreach)
        return {"token": token, **snapshot(chat, cid)}


def visit(request, token, turn=None):
    received = datetime.now(timezone.utc)
    state = request.app.state
    account, cid, key = access(token)
    with session_db(state) as db:
        chat = Conversations(db, account)
        if key is None:
            row = db.execute("""SELECT id FROM ndr.conversations WHERE account_ref=%s
                AND attempted_at > now() - interval '24 hours'""", (account,)).fetchone()
            if not row:
                raise HTTPException(403)
            cid = row[0]
        else:
            row = db.execute("""SELECT awb, ndr_id, state FROM ndr.conversations
                                WHERE account_ref=%s AND id=%s""", (account, cid)).fetchone()
            if not row:
                raise HTTPException(403)
            if row[2] == "new":
                with TMSClient(key) as client:
                    report, source = latest_report(client, key, row[0])
                    if not report or report.ndr_id != row[1]:
                        raise HTTPException(410)
                    start_chat(chat, client, row[0], report, source, state.outreach)
        if turn:
            stop = interpret_reply(turn.text).kind == "opt_out"
            if not stop and chat.get(cid).proposal_version != turn.version:
                raise HTTPException(409)
            with (TMSClient(key) if key else nullcontext(DemoParcel(account))) as client:
                opt = OptOuts(db, client, key, state.retries if key else None, state.outreach)
                respond(chat, client, opt, cid, turn.text, received_at=received, model=state.model,
                        expected_version=turn.version, retain_original=key is not None)
            if chat.reply_recorded:
                state.outreach.cancel((account, cid))
        return snapshot(chat, cid)


@router.post("/api/chat/history")
def history(request: Request, x_chat_token: str = Header(default="")):
    return visit(request, x_chat_token)


@router.post("/api/chat/messages")
def message(body: Turn, request: Request, x_chat_token: str = Header(default="")):
    return visit(request, x_chat_token, body)
