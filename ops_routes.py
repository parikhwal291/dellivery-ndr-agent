"""Authenticated operations desk for the configured sandbox account."""
from collections import deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import os
import re
import secrets
from threading import Lock
from time import monotonic
from typing import Literal
import unicodedata
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from psycopg import Error
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from conversations import Conversations
from customer_chat import WEB, private_token
from eval_routes import database
from openings import QUESTIONS
from poll_ndrs import configured_api_key


router = APIRouter(include_in_schema=False)
COOKIE = "desk_session"
SESSION_SECONDS = 4 * 3600
PAGE_SIZE = 30
REPLIES = {
    "reviewing": {
        "en": "A member of the delivery team is reviewing your case.",
        "hi": "डिलीवरी टीम का एक सदस्य आपकी समस्या देख रहा है।",
        "hinglish": "Delivery team ka ek member aapka case dekh raha hai.",
        "ta": "டெலிவரி குழுவில் ஒருவர் உங்கள் கோரிக்கையைப் பார்க்கிறார்.",
    },
    "details": {
        "en": "What would you like us to check about this delivery?",
        "hi": "इस डिलीवरी के बारे में आप क्या जाँच करवाना चाहते हैं?",
        "hinglish": "Is delivery ke baare mein aap kya check karwana chahenge?",
        "ta": "இந்த டெலிவரி பற்றி எதைச் சரிபார்க்க வேண்டும்?",
    },
}
CaseState = Literal["all", "new", "waiting", "confirming", "pending", "handoff", "resolved", "closed", "blocked"]
# The desk handles delivery. Block financial wording even if it could be a denial.
_FINANCIAL_WORDING = re.compile(
    r"\b(?:re[\W_]*fund\w*|dis[\W_]*count\w*|reimburse\w*|cash[\W_]*back|rebates?|vouchers?|coupons?|"
    r"money\W+back|return\W+(?:your|the)\W+(?:money|payment|amount)|"
    r"(?:paise|paisa|rupay[ea])\W+(?:wapas|vaapas|wapis|vapas)|"
    r"free\W+(?:delivery|shipping)|(?:delivery|shipping)\W+(?:(?:is|will\W+be)\W+)?free|"
    r"no\W+(?:charge|delivery\W+fee)|waiv\w*)\b|"
    r"\d+\s*(?:%|per\s*cent)\s*(?:off|less|कम|தள்ளுபடி)|"
    r"रिफ[ं़]?ड|रीफंड|डिस्काउंट|छूट|पैस[ेा]\s+वापस|राशि\s+वापस|मुफ़?्त|"
    r"ரீ?ஃ?பண்ட்|தள்ளுபடி|சலுகை|இலவச|பண(?:ம்|த்தைத்?)\s+திருப்பி"
)

# The desk never quotes prices or issues credits. Cover currency and price
# language independently of the exact promise, while allowing times and addresses.
_PRICE_OR_CREDIT = re.compile(
    r"₹|\b(?:inr|rs|rupees?|rupay[ae]|rupaiy[ae]|paise|paisa|prices?|pricing|"
    r"credit(?:ed|ing|s)?|payback|concessions?|savings?|cheaper)\b|"
    r"\bpay\W+(?:you\W+)?back\b|\b(?:delivery|shipping)\W+(?:is\W+|will\W+be\W+)?on\W+us\b|"
    r"\b(?:reduce|lower|cut)\W+(?:(?:your|the)\W+)?(?:bill|total|amount|cost|charges?)\b|"
    r"\b(?:amount|payment|money|cash|funds?)\W+(?:back|returned|reversed)\b|"
    r"\b(?:pay|charge)\W+(?:only\W+)?half\b|\bhalf\W+(?:the\W+)?(?:usual\W+)?(?:off|cost|rate|amount)\b|"
    r"\d+\s*(?:off\b|less\b)|\baadh[aei]\W+(?:daam|dam|keemat|kimat|rate)\b|"
    r"रुप[यए]|कीमत|क़ीमत|आध[ेी]\s*दाम|(?:रकम|राशि|पैसे|भुगतान)\s*(?:लौटा|वापस|कम)|"
    r"ரூபா|ரூ\.|விலை|பண(?:ம்|த்தைத்?)\s*திரும்ப"
)


def financial_wording(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return bool(_FINANCIAL_WORDING.search(text) or _PRICE_OR_CREDIT.search(text))


class DeskSessions:
    def __init__(self):
        self.lock = Lock()
        self.sessions = {}
        self.failures = deque()

    def login(self, supplied: str):
        password = os.getenv("DESK_PASSWORD", "")
        if len(password) < 24:
            raise HTTPException(503, "Desk login has not been configured.")
        with self.lock:
            now = monotonic()
            while self.failures and self.failures[0] <= now - 60:
                self.failures.popleft()
            if len(self.failures) >= 8:
                raise HTTPException(429, "Too many failed attempts. Try again in a minute.")
            if not hmac.compare_digest(supplied.encode("utf-8"), password.encode("utf-8")):
                self.failures.append(now)
                raise HTTPException(401, "Incorrect desk password.")
            self.sessions = {token: expiry for token, expiry in self.sessions.items() if expiry > now}
            if len(self.sessions) >= 32:
                del self.sessions[next(iter(self.sessions))]
            token = secrets.token_urlsafe(32)
            self.sessions[token] = now + SESSION_SECONDS
            return token

    def valid(self, token: str):
        with self.lock:
            return self.sessions.get(token, 0) > monotonic()

    def logout(self, token: str):
        with self.lock:
            self.sessions.pop(token, None)


class Login(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=256)


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: Literal["reviewing", "details"] | None = None
    text: SecretStr | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def exactly_one_reply(self):
        if (self.template is None) == (self.text is None):
            raise ValueError("Choose one reply.")
        if self.text is not None:
            text = self.text.get_secret_value()
            if not text.strip() or "\x00" in text:
                raise ValueError("Invalid reply.")
            text.encode("utf-8")
        return self


def same_site_request(request: Request):
    # A cross-origin form cannot set this header. The app does not allow CORS.
    if request.headers.get("x-desk-request") != "1":
        raise HTTPException(403, "Open the desk to make this request.")


def authenticated(request: Request):
    if not request.app.state.desk.valid(request.cookies.get(COOKIE, "")):
        raise HTTPException(401, "Sign in to the desk.")


def desk_db(request: Request):
    try:
        key = configured_api_key()
        with database(request.app.state) as db:
            yield Conversations(db, sha256(key.encode()).hexdigest()), key
    except SystemExit:
        raise HTTPException(503, "The desk is temporarily unavailable.") from None


async def safe_response(request, call_next):
    try:
        response = await call_next(request)
    except (SystemExit, Error, ValueError):
        response = JSONResponse({"detail": "The desk is temporarily unavailable."}, status_code=503)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/ops")
def desk_page():
    return FileResponse(WEB / "ops.html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    })


@router.post("/api/ops/login", dependencies=[Depends(same_site_request)])
def login(body: Login, request: Request):
    sessions = request.app.state.desk
    token = sessions.login(body.password.get_secret_value())
    sessions.logout(request.cookies.get(COOKIE, ""))
    response = JSONResponse({"signed_in": True})
    local = request.url.hostname in ("127.0.0.1", "localhost", "::1")
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path="/api/ops", httponly=True,
                        samesite="strict", secure=request.url.scheme == "https" or not local)
    return response


@router.get("/api/ops/session", dependencies=[Depends(authenticated)])
def session():
    return {"signed_in": True}


@router.post("/api/ops/logout", dependencies=[Depends(same_site_request)])
def logout(request: Request):
    request.app.state.desk.logout(request.cookies.get(COOKIE, ""))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/api/ops")
    return response


def metrics(chat, since):
    """Count verified delivery outcomes only for shipments contacted in the window."""
    with chat.db.cursor(row_factory=dict_row) as rows:
        data = rows.execute("""
            WITH cohort AS (
                SELECT awb, bool_or(contacted_at IS NOT NULL) AS contacted,
                    bool_or(EXISTS (SELECT 1 FROM ndr.messages m WHERE m.conversation_id=c.id
                        AND m.sender='customer')) AS replied
                FROM ndr.conversations c WHERE c.account_ref=%s AND c.attempted_at >= %s
                GROUP BY awb
            ), latest AS (
                SELECT DISTINCT ON (a.awb) a.awb, a.kind,
                    EXTRACT(EPOCH FROM (c.resolved_at - c.attempted_at))/60 AS minutes
                FROM cohort JOIN ndr.actions a USING (awb)
                JOIN ndr.conversations c ON c.id=a.conversation_id
                WHERE cohort.contacted AND a.account_ref=%s AND c.attempted_at >= %s
                    AND a.status='succeeded' AND a.kind<>'opt-out'
                ORDER BY a.awb, COALESCE(c.resolved_at, a.created_at) DESC,
                    a.created_at DESC, a.idempotency_key DESC
            )
            SELECT count(*) FILTER (WHERE contacted) AS contacted,
                   count(*) FILTER (WHERE replied) AS replied,
                   count(latest.awb) AS resolved,
                   count(*) FILTER (WHERE contacted AND latest.kind IN
                       ('reattempt','address','payment-mode')) AS rescued,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY latest.minutes) AS median_minutes
            FROM cohort LEFT JOIN latest USING (awb)
        """, (chat.account, since, chat.account, since)).fetchone()
    data["rescued_pct"] = round(100 * data["rescued"] / data["contacted"], 1) if data["contacted"] else None
    return data


@router.get("/api/ops/cases", dependencies=[Depends(authenticated)])
def cases(state: CaseState = "all", reason: str = "", days: int = 7, page: int = 1, desk=Depends(desk_db)):
    if days not in (1, 7, 30) or page < 1 or page > 10000 or (reason and reason not in QUESTIONS):
        raise HTTPException(422, "Invalid filter.")
    since = datetime.now(timezone.utc) - timedelta(days=days)
    chat, _ = desk
    with chat.db.cursor(row_factory=dict_row) as rows:
        results = rows.execute("""
                WITH cases AS (
                    SELECT c.id, c.awb, s.brand, c.reason_code, c.language, c.attempted_at,
                        c.operator_id IS NOT NULL AS owned,
                        CASE WHEN o.customer_ref IS NOT NULL THEN 'blocked' ELSE c.state END AS state
                    FROM ndr.conversations c JOIN ndr.shipments s USING (account_ref, awb)
                    LEFT JOIN ndr.opt_outs o USING (account_ref, customer_ref)
                    WHERE c.account_ref=%s AND c.attempted_at >= %s
                )
                SELECT * FROM cases WHERE (%s='all' OR state=%s) AND (%s='' OR reason_code=%s)
                ORDER BY attempted_at DESC, id LIMIT %s OFFSET %s
        """, (chat.account, since, state, state, reason, reason, PAGE_SIZE + 1,
              (page - 1) * PAGE_SIZE)).fetchall()
    return {"cases": results[:PAGE_SIZE], "more": len(results) > PAGE_SIZE, "metrics": metrics(chat, since)}


def find(chat, cid, *, lock=False):
    try:
        return chat.get(cid, lock=lock)
    except LookupError:
        raise HTTPException(404, "Case not found.") from None


@router.get("/api/ops/cases/{cid}", dependencies=[Depends(authenticated)])
def detail(cid: UUID, desk=Depends(desk_db)):
    chat, key = desk
    case = find(chat, cid)
    with chat.db.cursor(row_factory=dict_row) as rows:
        parcel = rows.execute("""
            SELECT awb, brand FROM ndr.conversations JOIN ndr.shipments USING (account_ref, awb)
            WHERE account_ref=%s AND id=%s
        """, (chat.account, cid)).fetchone()
        messages = rows.execute("""
            SELECT m.sender, m.created_at, COALESCE(m.operator_text, m.raw_text, m.masked_text) AS text
            FROM ndr.messages m JOIN ndr.conversations c ON c.id=m.conversation_id
            WHERE c.account_ref=%s AND c.id=%s ORDER BY m.id
        """, (chat.account, cid)).fetchall()
        events = rows.execute("""
            SELECT e.event_code, e.occurred_at, c.attempt_no
            FROM ndr.timeline_events e JOIN ndr.conversations c ON c.id=e.conversation_id
            WHERE c.account_ref=%s AND c.awb=%s ORDER BY e.id DESC
        """, (chat.account, parcel["awb"])).fetchall()
    active = not case.blocked and case.state not in ("resolved", "closed")
    return {**parcel, "reason_code": case.reason_code, "language": case.language,
            "state": "blocked" if case.blocked else case.state, "owned": bool(case.operator_id),
            "active": active, "messages": messages, "events": events,
            "chat_path": "/#" + private_token(cid, key) if active else None}


@router.post("/api/ops/cases/{cid}/takeover", dependencies=[Depends(authenticated), Depends(same_site_request)])
def takeover(cid: UUID, request: Request, desk=Depends(desk_db)):
    chat, _ = desk
    with chat.db.transaction():
        case = find(chat, cid, lock=True)
        if case.blocked or case.state in ("closed", "resolved"):
            raise HTTPException(409, "This case is closed.")
        if not case.operator_id:
            chat.db.execute("""
                UPDATE ndr.conversations SET operator_id='desk', reminder_due_at=NULL, handoff_due_at=NULL,
                    state=CASE WHEN state='pending' THEN state ELSE 'handoff' END,
                    draft=CASE WHEN state='pending' THEN draft ELSE '{}' END,
                    proposal_version=proposal_version + CASE WHEN state='pending' THEN 0 ELSE 1 END
                WHERE account_ref=%s AND id=%s
            """, (chat.account, cid))
            chat._event(cid, "desk_takeover")
    request.app.state.outreach.cancel((chat.account, cid))
    return {"owned": True}


@router.post("/api/ops/cases/{cid}/reply", dependencies=[Depends(authenticated), Depends(same_site_request)])
def desk_reply(cid: UUID, body: Reply, desk=Depends(desk_db)):
    chat, _ = desk
    case = find(chat, cid)
    operator_text = body.text.get_secret_value() if body.text is not None else None
    if operator_text is not None and financial_wording(operator_text):
        raise HTTPException(422, "Keep replies about delivery. Payment offers and refunds are handled by the seller.")
    masked = REPLIES[body.template][case.language or "en"] if body.template else "[DESK REPLY]"
    if not chat.record_outreach(cid, sender="operator", masked_text=masked, operator_text=operator_text):
        raise HTTPException(409, "Take over an active case before sending a reply.")
    return {"sent": True}
