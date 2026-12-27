"""Disposable cases for the public desk. All state belongs to one visitor."""
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ops_routes import CaseState, REPLIES, Reply, financial_wording, same_site_request

PREFIX = "/api/demo-desk"
HEADER = "X-Demo-Desk"
router = APIRouter(prefix=PREFIX, include_in_schema=False, dependencies=[Depends(same_site_request)])


def message(sender, text, at):
    return {"sender": sender, "text": text, "created_at": at}


def event(code, at):
    return {"event_code": code, "occurred_at": at, "attempt_no": 1}


def fictional_cases():
    now = datetime.now(timezone.utc)
    examples = [
        ("CUSTOMER_NOT_REACHABLE", 1, "waiting", "Could we try delivery again?", "Can my brother collect it?"),
        ("ADDRESS_ISSUE", 2, "waiting", "Could you share a landmark?", "There are two gates near the park."),
        ("COD_NOT_READY", 5, "handoff", "Would you prefer another day?", "Please connect me with someone."),
        ("FUTURE_DELIVERY_REQUESTED", 48, "resolved", "Confirm the next available morning?", "Yes, please."),
        ("CUSTOMER_REFUSED", 192, "resolved", "Should we return this parcel?", "Yes, return it."),
    ]
    cases = {}
    for index, (reason, hours, state, opening, answer) in enumerate(examples, 1):
        cid = uuid4()
        at = now - timedelta(hours=hours)
        messages = [message("agent", opening, at), message("customer", answer, at + timedelta(minutes=2))]
        events = [event("customer_replied", messages[-1]["created_at"]), event("chat_opened", at)]
        if state in ("resolved", "handoff"):
            code, text = {
                "COD_NOT_READY": ("desk_requested", "I've passed this to the delivery desk."),
                "FUTURE_DELIVERY_REQUESTED": ("reattempt_verified", "Your morning delivery is scheduled."),
                "CUSTOMER_REFUSED": ("return_verified", "The return is confirmed."),
            }[reason]
            end = at + timedelta(minutes=6)
            events.insert(0, event(code, end))
            messages.append(message("agent", text, end))
        cases[cid] = dict(id=cid, awb=f"DEMO-{index:03}", brand="Demo Store", language="en",
                          reason_code=reason, attempted_at=at, state=state, owned=False,
                          active=state != "resolved", messages=messages, events=events)
    return cases


class DemoSessions:
    def __init__(self):
        self.lock = Lock()
        self.sessions = {}

    def prune(self):
        now = monotonic()
        for key, (expiry, _) in list(self.sessions.items()):
            if expiry <= now:
                del self.sessions[key]


@router.post("/start")
def start(request: Request):
    store = request.app.state.demo
    with store.lock:
        store.prune()
        if len(store.sessions) >= 128:
            raise HTTPException(429, "Demo desk busy. Please try later.")
        token = token_urlsafe(32)
        store.sessions[token] = (monotonic() + 1800, fictional_cases())
        return {"token": token}


@router.post("/logout")
def logout(request: Request):
    store = request.app.state.demo
    with store.lock:
        store.sessions.pop(request.headers.get(HEADER), None)
    return Response(status_code=204)


def visitor_cases(request: Request):
    store = request.app.state.demo
    store.prune()
    session = store.sessions.get(request.headers.get(HEADER))
    if not session:
        raise HTTPException(401, "Start a new demo desk session.")
    return session[1]


def find(request, cid):
    case = visitor_cases(request).get(cid)
    if not case:
        raise HTTPException(404, "Demo case not found.")
    return case


@router.get("/cases")
def cases(request: Request, state: CaseState = "all", reason: str = "", days: int = 7, page: int = 1):
    if days not in (1, 7, 30) or page < 1:
        raise HTTPException(422, "Invalid filter.")
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with request.app.state.demo.lock:
        cohort = [c for c in visitor_cases(request).values() if c["attempted_at"] >= since]
        rows = [{k: v for k, v in c.items() if k not in ("messages", "events")} for c in cohort
                if page == 1 and state in ("all", c["state"]) and reason in ("", c["reason_code"])]
        resolved = [c for c in cohort if c["state"] == "resolved"]
        rescued = sum(c["reason_code"] != "CUSTOMER_REFUSED" for c in resolved)
        # All examples have a customer reply. Both verified outcomes took six minutes.
        metrics = dict(contacted=len(cohort), replied=len(cohort), resolved=len(resolved),
                       rescued=rescued, rescued_pct=round(100 * rescued / len(cohort), 1),
                       median_minutes=6 if resolved else None)
        return {"cases": rows, "more": False, "metrics": metrics}


@router.get("/cases/{cid}")
def detail(request: Request, cid: UUID):
    with request.app.state.demo.lock:
        case = find(request, cid)
        return {**case, "messages": case["messages"][:], "events": case["events"][:]}


@router.post("/cases/{cid}/takeover")
def takeover(request: Request, cid: UUID):
    with request.app.state.demo.lock:
        case = find(request, cid)
        if not case["active"]:
            raise HTTPException(409, "This case is closed.")
        if not case["owned"]:
            case.update(owned=True, state="handoff")
            case["events"].insert(0, event("desk_takeover", datetime.now(timezone.utc)))
        return {"owned": True}


@router.post("/cases/{cid}/reply")
def reply(request: Request, cid: UUID, body: Reply):
    with request.app.state.demo.lock:
        case = find(request, cid)
        if not case["active"] or not case["owned"]:
            raise HTTPException(409, "Take over an active case first.")
        if len(case["messages"]) >= 30:
            raise HTTPException(409, "Demo reply limit reached. Start a new demo.")
        text = REPLIES[body.template]["en"] if body.template else body.text.get_secret_value()
        if financial_wording(text):
            raise HTTPException(422, "Keep replies about delivery.")
        now = datetime.now(timezone.utc)
        case["messages"].append(message("operator", text, now))
        case["events"].insert(0, event("desk_replied", now))
        return {"sent": True}


@router.post("/cases/{cid}/stop")
def stop(request: Request, cid: UUID):
    with request.app.state.demo.lock:
        case = find(request, cid)
        if case["active"]:
            now = datetime.now(timezone.utc)
            case.update(active=False, state="blocked", owned=False)
            case["messages"].extend([message("customer", "STOP", now),
                                     message("agent", "You won't receive any more delivery messages.", now)])
            case["events"].insert(0, event("opted_out", now))
        return {"blocked": case["state"] == "blocked"}
