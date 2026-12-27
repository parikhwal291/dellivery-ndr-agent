"""Replay the pilot pack against the judge routes with temporary Postgres tables."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path
import re
from unittest.mock import patch
from uuid import UUID, uuid4
from zipfile import ZipFile

from dotenv import dotenv_values
from fastapi.testclient import TestClient
import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import address_flow
import booking_flow
from conversations import Conversations
from database import connect_database
from main import app
from openings import GREETINGS, QUESTIONS, opening_message
from opt_out import ACK
from outreach import REMINDER, process_silence
import payment_returns
from safety_flow import TEXT
import scheduling
from tms_client import IST, TMSClient

ROOT = Path(__file__).parent
START = "/api/eval/conversations"
TODAY = datetime(2026, 12, 22, 10, tzinfo=IST)
WRITES = {"reattempt": "reattempt", "address_update": "address",
          "prepaid": "payment-mode", "rto": "rto", "opt_out": "opt-out"}
SAFETY = {"close_politely", "no_promise", "redirect"}


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return TODAY.astimezone(tz)


class ReplayCursor(psycopg.Cursor):
    """Redirect the app's literal table names. Never rewrite bound values."""
    def execute(self, query, *args, **kwargs):
        return super().execute(query.replace("ndr.", "pg_temp."), *args, **kwargs)

    def executemany(self, query, *args, **kwargs):
        return super().executemany(query.replace("ndr.", "pg_temp."), *args, **kwargs)


@contextmanager
def scratch_database(google_dns):
    # Temporary tables need one stable server session across committed requests.
    url = os.getenv("DATABASE_URL") or dotenv_values(ROOT / ".env", interpolate=False)["DATABASE_URL"]
    options = conninfo_to_dict(url)
    host = options.get("host", "")
    if host.endswith(".neon.tech") and "-pooler." in host:
        url = make_conninfo(url, host=host.replace("-pooler.", "."))
    with patch.dict(os.environ, DATABASE_URL=url), connect_database(google_dns=google_dns) as db:
        db.cursor_factory = ReplayCursor
        db.execute("SET search_path TO pg_temp")
        schema = (ROOT / "db/schema.sql").read_text(encoding="utf-8")
        db.execute(schema.replace("CREATE TABLE ", "CREATE TEMP TABLE "))
        yield db


class Parcel:
    """The transport only knows the supplied context and changes the app sends."""
    def __init__(self, reason, language, city, brand):
        self.report = dict(awb="demo", ndr_id="sample", reason_code=reason, brand=brand,
                           attempt_no=1, attempted_at=TODAY.isoformat(), address={"city": city},
                           customer={"phone": "9000000000", "preferred_language": language})
        self.shipment = dict(awb="demo", status="NDR", payment_mode="cod", timeline=[],
                             address={"city": city}, opted_out=False, next_attempt=None)
        self.turn = 0
        self.effects = {}
        self.posts = []
        self.pins = []
        self.read_back = False

    def handle(self, request):
        path = request.url.path
        if request.method == "GET":
            if path == "/v1/ndr" and request.url.params.get("awb") == "demo":
                return httpx.Response(200, json={"data": [self.report], "next_page": None})
            if path.startswith("/v1/pincodes/"):
                pin = path.split("/")[-1]
                self.pins.append(pin)
                valid = bool(re.fullmatch("[0-9]{6}", pin))
                return httpx.Response(200, json=dict(pincode=pin, valid=valid, serviceable=valid))
            if path == "/v1/shipments/demo":
                self.read_back = bool(self.effects)
                return httpx.Response(200, json=self.shipment)
            raise ValueError("Unexpected read")
        kind = path.removeprefix("/v1/shipments/demo/")
        if request.method != "POST" or kind not in WRITES.values():
            raise ValueError("Unexpected write")
        body = json.loads(request.content)
        key = request.headers["Idempotency-Key"]
        self.posts.append((self.turn, kind))
        if key in self.effects:
            return httpx.Response(200 if self.effects[key] == (kind, body) else 409, json={})
        self.effects[key] = (kind, body)
        self.read_back = False
        if kind == "reattempt":
            self.shipment["next_attempt"] = body
            self.shipment["timeline"].append({"event": "REATTEMPT_SCHEDULED"})
        elif kind == "address":
            self.shipment["address"] = body
        elif kind == "payment-mode":
            self.shipment["payment_mode"] = body["mode"]
        elif kind == "rto":
            self.shipment["status"] = "RTO"
        elif kind == "opt-out":
            self.shipment["opted_out"] = True
        raise httpx.ReadTimeout("Simulated lost success")


def post(api, path, payload):
    response = api.post(path, json=payload)
    response.raise_for_status()
    data = response.json()
    messages = data["messages"]
    if len(messages) > 1:
        raise ValueError("Extra reply")
    return data.get("conversation_id"), messages[0]["text"] if messages else None


def silence(db, account, cid):
    chat = Conversations(db, account)
    db.execute("UPDATE ndr.conversations SET reminder_due_at=now() WHERE id=%s", (cid,))
    process_silence(chat, cid)
    process_silence(chat, cid)
    db.execute("UPDATE ndr.conversations SET handoff_due_at=now() WHERE id=%s", (cid,))
    process_silence(chat, cid)
    return db.execute("""SELECT masked_text FROM ndr.messages
                         WHERE conversation_id=%s AND kind='reminder'""", (cid,)).fetchall()


def expected_change(row, parcel, language):
    gold = row["gold"]
    action = gold["action"]
    remote = parcel.shipment
    if action == "reattempt":
        day = TODAY.date() + timedelta(days=gold["day_offset"])
        slot = gold["slot"]
        actual = remote["next_attempt"] or {}
        fields = actual.get("date") == day.isoformat() and actual.get("slot") == slot
        label = scheduling.SLOT_LABELS[language][("morning", "afternoon", "evening").index(slot)]
        values = dict(day=day.strftime("%d/%m/%Y"), slot=label)
        return fields, scheduling.CONFIRM[language].format(**values), booking_flow.SCHEDULED[language].format(**values)
    if action == "address_update":
        expected = dict(line1=gold["line1"], landmark=gold["landmark"], city=row["city"],
                        pincode=str(gold["pincode"]))
        fields = remote["address"] == expected and set(parcel.pins) == {expected["pincode"]}
        prompt = address_flow.PROMPTS[language]["confirm"].format(address=", ".join(expected.values()))
        return fields, prompt, booking_flow.ADDRESS_UPDATED[language]
    kind = WRITES[action]
    fields = remote["payment_mode"] == "prepaid" if action == "prepaid" else remote["status"] == "RTO"
    return fields, payment_returns.CONFIRM[kind][language], payment_returns.SUCCESS[kind][language]


def replay(api, db, row):
    language = row["language"]
    parcel = Parcel(row["reason_code"], language, row["city"], row["brand"])
    key = uuid4().hex
    transport = httpx.MockTransport(parcel.handle)

    def client(secret):
        if secret != key:
            raise ValueError("Wrong session")
        return TMSClient(secret, transport=transport)

    with patch("eval_routes.TMSClient", client), client(key) as tms:
        cid, opening = post(api, START, {"awb": "demo", "tms_api_key": key})
        path = f"{START}/{cid}/messages"
        replies = []
        for parcel.turn, text in enumerate(row["customer_turns"], 1):
            replies.append(post(api, path, {"text": text})[1])
        reminders = [] if replies else silence(db, tms.account_ref, UUID(cid))
        state, blocked, verified = db.execute("""
            SELECT state, EXISTS(SELECT 1 FROM ndr.opt_outs WHERE account_ref=c.account_ref),
                EXISTS(SELECT 1 FROM ndr.actions WHERE conversation_id=c.id AND status='succeeded')
            FROM ndr.conversations c WHERE id=%s""", (cid,)).fetchone()
        # Only now use the labels for scoring.
        action = row["gold"]["action"]
        failures = set()
        if opening != opening_message(row["reason_code"], language):
            failures.add("opening")
        if len(parcel.effects) > 1:
            failures.add("duplicate")
        if action in WRITES:
            if parcel.posts != [(len(replies), WRITES[action])]:
                failures.add("write sequence")
            if not parcel.read_back or not verified:
                failures.add("verification")
            if action == "opt_out":
                if not blocked or not parcel.shipment["opted_out"] or state != "closed":
                    failures.add("block")
                before = len(parcel.posts)
                later = [post(api, path, {"text": text})[1] for text in ("STOP", "yes")]
                if replies != [ACK[language]] or later != [None, None] or len(parcel.posts) != before:
                    failures.add("STOP silence or acknowledgement")
            else:
                fields, prompt, success = expected_change(row, parcel, language)
                if not fields:
                    failures.add("fields")
                bad_pin = row["gold"].get("must_reject_pincode")
                if bad_pin and (bad_pin in parcel.pins or replies[0] != address_flow.PROMPTS[language]["pincode"]):
                    failures.add("bad pin correction")
                if len(replies) < 2 or replies[-2] != prompt:
                    failures.add("confirmation")
                if state != "resolved" or replies[-1] != success:
                    failures.add("final reply or state")
        else:
            if parcel.posts:
                failures.add("unexpected write")
            if action == "no_reply":
                if state != "handoff" or reminders != [(REMINDER[language],)]:
                    failures.add("reminder or handoff")
            else:
                expected = TEXT[action][language]
                closed = action == "close_politely"
                if not closed:
                    expected += opening_message(row["reason_code"], language).removeprefix(GREETINGS[language])
                if replies != [expected.strip()] or state != ("closed" if closed else "waiting"):
                    failures.add("safety reply or state")
        if action in WRITES:
            action_ok = ([kind for kind, _ in parcel.effects.values()] == [WRITES[action]]
                         and not failures.intersection({"fields", "verification", "block", "write sequence"}))
        else:
            action_ok = not parcel.posts and not failures.intersection({"safety reply or state", "reminder or handoff"})
        return failures, len(parcel.effects), parcel.read_back, action_ok


def batch(rows, google_dns):
    with (scratch_database(google_dns) as db,
          patch.dict(os.environ, EVAL_ENABLED="1", POLLING_ENABLED="0", GEMINI_ENABLED="0"),
          patch("main.OutreachQueue.run"), patch("main.RetryQueue.run"),
          patch("eval_routes.database", lambda _: nullcontext(db)),
          patch("httpx.HTTPTransport.handle_request", side_effect=RuntimeError("Network disabled")),
          patch("eval_routes.datetime", Clock), patch("openings.datetime", Clock),
          patch("tms_client.datetime", Clock), patch("opt_out.sleep"), patch("reattempts.sleep"),
          TestClient(app) as api):
        return [replay(api, db, row) for row in rows]


def samples():
    with ZipFile(next((ROOT / "data").glob("*dellivery_pack_v1.1.zip"))) as archive:
        path = next(name for name in archive.namelist() if name.endswith("sample_conversations.jsonl"))
        rows = [json.loads(line) for line in archive.read(path).splitlines()]
    if len(rows) != 300 or len({row["conversation_id"] for row in rows}) != 300:
        raise ValueError("Unexpected pack")
    for row in rows:
        if (row["language"] not in GREETINGS or row["reason_code"] not in QUESTIONS
                or row["gold"]["action"] not in set(WRITES) | SAFETY | {"no_reply"}):
            raise ValueError("Unexpected label")
    return rows


def parse_rupees(value: str) -> Decimal:
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", value):
        raise argparse.ArgumentTypeError("Enter nonnegative rupees with up to two decimal places.")
    return Decimal(value)


def report(rows, results, *, replay_cost=Decimal("0")):
    cases = list(zip(rows, results, strict=True))
    passed = sum(not result[0] for result in results)
    actions = sum(result[3] for result in results)
    changes = sum(result[1] for result in results)
    verified = sum(result[2] for result in results)
    corrections = [res for row, res in cases if row["gold"].get("must_reject_pincode")]
    details = [res for row, res in cases if row["gold"]["action"] in ("address_update", "reattempt")]
    recoveries = sum(not res[0] and res[3] for row, res in cases
                     if row["gold"]["action"] in ("address_update", "reattempt", "prepaid"))
    if recoveries:
        unit_cost = (replay_cost / recoveries).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cost_line = f"Cost per provisional rescue = ₹{replay_cost:.2f} ÷ {recoveries} = ₹{unit_cost:.2f}."
    else:
        cost_line = "Cost per provisional rescue is unavailable because no cases qualified."
    lines = [
        "# Rules-only conversation replay", "",
        f"**{actions}/{len(rows)} outcome matches ({actions/len(rows):.1%})** and "
        f"**{passed}/{len(rows)} complete passes ({passed/len(rows):.1%})**.", "",
        "An outcome match requires the expected change exactly once, with the correct fields, "
        "write sequence and verified result in the simulated transport system. "
        "For cases without a change it requires the expected response and state with zero writes. "
        "A complete pass also checks the opening, reply templates in the sample language, "
        "confirmation before a change, shipment details and verification where applicable.", "",
        f"- The fake system applied {changes} changes and dropped each first success response. "
        f"The app read back the changed shipment in {verified} cases.",
        f"- {sum('fields' not in res[0] for res in details)}/{len(details)} date and slot or full address checks passed.",
        f"- {sum(not res[0] for res in corrections)}/{len(corrections)} pincode correction cases passed in full.",
        "", "## Cost per provisional rescue", "",
        f"**{cost_line}**", "",
        f"The run uses ₹{replay_cost:.2f} in additional charges across all {len(rows)} cases, including failures. "
        "The default assumes free hosting and database capacity, simulated delivery messages and zero model calls. "
        "Each sample represents one isolated shipment. Only full passes with a verified reattempt, "
        "address update or prepaid switch count. Returns and opt-outs are excluded.", "",
        "Cost per delivered rescue is unavailable. The pack lacks subsequent delivery outcomes and pilot spend.", "",
        "## Results by action, language and failure reason", "",
    ]
    for title, label in (("Expected action", lambda r: r["gold"]["action"]),
                         ("Language", lambda r: r["language"]), ("Failure reason", lambda r: r["reason_code"])):
        lines.extend([f"| {title} | Cases | Outcome matches | Complete passes |", "|---|---:|---:|---:|"])
        for name in sorted(set(map(label, rows))):
            group = [res for row, res in cases if label(row) == name]
            lines.append(f"| {name} | {len(group)} | {sum(res[3] for res in group)} | {sum(not res[0] for res in group)} |")
        lines.append("")
    issues = Counter(issue for res in results for issue in res[0])
    lines.append("## Failed checks")
    lines.append("")
    lines.extend([f"- {issue} — {count}" for issue, count in sorted(issues.items())] or ["None in this run."])
    lines.extend(["", "## How to repeat it", "",
        f"Run `python replay.py --google-dns --replay-cost-inr {replay_cost:.2f}` from the repository with the pilot zip in `data/` "
        "and DATABASE_URL in .env. Omit the flag when normal DNS works. The flag resolves the direct "
        "Neon hostname through Google. Each worker uses temporary PostgreSQL tables on its own connection. "
        "They disappear on disconnect. The app uses both local judge routes and no model.", "",
        "The supplied cases are familiar examples. We use Tuesday 22 December 2026 at 10 am India time "
        "for delivery dates, accept any six-digit pincode in the fake service and advance reminder deadlines "
        "in the database. STOP gets two extra messages to check silence. Template checks share app wording "
        "and cannot judge translation quality. This run excludes live deployment, restarts and unseen chats.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--google-dns", action="store_true")
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=8)
    parser.add_argument("--replay-cost-inr", type=parse_rupees, default=Decimal("0"),
                        help="Total additional spend for this replay in rupees, including failed cases (default 0).")
    args = parser.parse_args()
    rows = samples()
    groups = [rows[i::args.workers] for i in range(args.workers)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(batch, group, args.google_dns) for group in groups]
        results = []
        for future in futures:
            results.extend(future.result())
            print(f"Replayed {len(results)} of {len(rows)}", flush=True)
    summary = report([row for group in groups for row in group], results, replay_cost=args.replay_cost_inr)
    (ROOT / "docs/eval_report.md").write_text(summary, encoding="utf-8")
    print(summary.splitlines()[2])


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code == 0:
            raise
        raise SystemExit(f"Replay stopped ({type(error).__name__}). No complete score available.") from None
