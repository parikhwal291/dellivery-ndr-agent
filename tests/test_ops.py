"""Check desk authentication and takeover using fictional sandbox cases."""
from contextlib import nullcontext
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from ops_routes import financial_wording
from tests.sandbox_case import RouteCase


PASSWORD = "fictional-desk-password-for-tests"
HEADERS = {"X-Desk-Request": "1"}
AUDIT_PROMISES = (
    "We will give you 100 rupees off this order.",
    "Your order will be half price.",
    "We will credit the full amount back to your account.",
)


class DeskWordingTests(unittest.TestCase):
    def test_payment_returns_and_price_cuts(self):
        for text in (*AUDIT_PROMISES, "You'll get ₹200 OFF.", "We can do half-price delivery.",
                     "We'll give you 10 per cent off.", "The amount will be credited back today.",
                     "We’ll send your payment back.", "You'll pay only half the price.",
                     "We'll pay you back tomorrow.", "You'll pay 20% less.", "We'll knock 50 off the bill.",
                     "We will reduce the total by 50.", "You will receive half the usual rate.",
                     "Delivery will be on us.", "Aapko delivery free milegi.",
                     "We will give you Rs. 50 back.", "Aapko 200 rupaye kam dene honge.",
                     "Aapka paisa lautayenge.", "Aapko aadhe daam mein milega.",
                     "आपको १०० रुपये कम देने होंगे।", "हम पूरी रकम लौटा देंगे।", "आधी कीमत पर मिलेगा।",
                     "உங்களுக்கு 100 ரூபாய் குறையும்.", "பணத்தைத் திரும்ப அளிப்போம்.", "பாதி விலையில் கிடைக்கும்."):
            with self.subTest(text=text):
                self.assertTrue(financial_wording(text))

    def test_delivery_details_remain_allowed(self):
        for text in ("Please meet the driver at gate 100.", "The courier is half an hour away.",
                     "Please leave the parcel with the front office.", "I can send the parcel back.",
                     "Can you confirm the address for cash on delivery?", "Please call back at 4 pm.",
                     "Kal shaam ko parcel le sakte hain?", "क्या आप आधे घंटे में घर पर होंगे?",
                     "பார்சலை நாளை காலை பெற்றுக்கொள்ள முடியுமா?"):
            with self.subTest(text=text):
                self.assertFalse(financial_wording(text))


class DeskLoginTests(unittest.TestCase):
    def test_login_cookie_and_logout_without_database(self):
        with patch.dict(os.environ, DESK_PASSWORD=PASSWORD, EVAL_ENABLED="0", POLLING_ENABLED="0",
                        CHAT_WORKERS="0"), patch("ops_routes.database") as db, \
                TestClient(app, base_url="https://testserver") as api:
            self.assertEqual(api.get("/ops").status_code, 200)
            denied = api.get("/api/ops/cases")
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.headers["cache-control"], "no-store")
            self.assertEqual(api.post("/api/ops/login", json={"password": PASSWORD}).status_code, 403)
            response = api.post("/api/ops/login", headers=HEADERS, json={"password": PASSWORD})
            self.assertEqual(response.status_code, 200)
            for flag in ("httponly", "secure", "samesite=strict"):
                self.assertIn(flag, response.headers["set-cookie"].lower())
            self.assertNotIn(PASSWORD, response.text)
            self.assertEqual(api.get("/api/ops/session").status_code, 200)
            session = api.cookies.get("desk_session")
            self.assertEqual(api.post("/api/ops/logout", headers=HEADERS).status_code, 204)
            api.cookies.set("desk_session", session)
            self.assertEqual(api.get("/api/ops/session").status_code, 401)
            db.assert_not_called()

    def test_failed_logins_are_limited_and_missing_config_disables_login(self):
        with patch.dict(os.environ, DESK_PASSWORD="", EVAL_ENABLED="0", POLLING_ENABLED="0",
                        CHAT_WORKERS="0"), TestClient(app, base_url="https://testserver") as api:
            args = {"headers": HEADERS, "json": {"password": "fictional-incorrect"}}
            self.assertEqual(api.post("/api/ops/login", **args).status_code, 503)
            with patch.dict(os.environ, DESK_PASSWORD=PASSWORD):
                for _ in range(8):
                    self.assertEqual(api.post("/api/ops/login", **args).status_code, 401)
                self.assertEqual(api.post("/api/ops/login", **args).status_code, 429)


class DeskRoutes(RouteCase):
    def login(self):
        self.api.base_url = "https://testserver"
        self.enterContext(patch.dict(os.environ, DESK_PASSWORD=PASSWORD))
        self.enterContext(patch("ops_routes.configured_api_key", return_value=self.secret))
        self.enterContext(patch("ops_routes.database", lambda _: nullcontext(self.db)))
        res = self.api.post("/api/ops/login", headers=HEADERS, json={"password": PASSWORD})
        self.assertEqual(res.status_code, 200)

    def test_typed_desk_reply_reaches_only_its_chat_and_stays_out_of_logs(self):
        self.open_chat()
        url = "/api/ops/cases/" + self.cid
        typed = "I will ask the courier to check the parcel.\nThanks for your patience."
        payload = {"text": typed}
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json=payload).status_code, 401)
        self.login()
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json=payload).status_code, 409)
        self.assertEqual(self.api.post(url + "/takeover", headers=HEADERS).status_code, 200)
        with self.assertLogs("httpx", level="INFO") as captured:
            result = self.api.post(url + "/reply", headers=HEADERS, json=payload)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("ask the courier", repr(captured.output))
        self.assertNotIn("ask the courier", result.text)
        self.assertNotIn("ask the courier", repr(self.chat.history(self.cid)))
        detail = self.api.get(url).json()
        self.assertEqual(detail["messages"][-1]["text"], typed)
        self.assertEqual(detail["events"][0]["event_code"], "operator_replied")
        token = detail["chat_path"].split("#")[1]
        with patch("customer_chat.configured_api_key", return_value=self.secret), \
                patch("customer_chat.database", lambda _: nullcontext(self.db)):
            history = self.api.post("/api/chat/history", headers={"X-Chat-Token": token}).json()
        self.assertEqual(history["messages"][-1]["text"], typed)
        self.assertTrue(self.say("remove my number"))
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json=payload).status_code, 409)
        self.assertEqual(sum(m.sender == "operator" for m in self.chat.history(self.cid)), 1)

    def test_typed_reply_rejects_money_promises_and_invalid_payloads(self):
        self.open_chat()
        self.login()
        url = "/api/ops/cases/" + self.cid
        self.assertEqual(self.api.post(url + "/takeover", headers=HEADERS).status_code, 200)
        for text in (*AUDIT_PROMISES, "We'll refund the full amount", "I can give you 20% off", "Shipping is free",
                     "Main paise wapas kar doonga", "आपको छूट मिलेगी", "பணம் திருப்பித் தரப்படும்"):
            with self.subTest(text=text):
                result = self.api.post(url + "/reply", headers=HEADERS, json={"text": text})
                self.assertEqual(result.status_code, 422)
                self.assertNotIn(text, result.text)
        for payload in ({"text": "   "}, {"text": "bad\x00input"}, {"text": "x" * 2001},
                        {"template": "details", "text": "Two messages in one request"}):
            self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json=payload).status_code, 422)
        self.assertFalse(any(m.sender == "operator" for m in self.chat.history(self.cid)))

    def test_takeover_exposes_original_only_to_desk_and_disarms_confirmation(self):
        self.open_chat()
        original = "  tomorrow evening  "
        self.assertTrue(self.say(original))
        url = "/api/ops/cases/" + self.cid
        self.assertEqual(self.api.get(url).status_code, 401)
        self.login()
        result = self.api.get(url)
        self.assertEqual(result.status_code, 200)
        detail = result.json()
        self.assertEqual(detail["messages"][1]["text"], original)
        self.assertTrue(detail["chat_path"].startswith("/#private."))
        self.assertNotIn(self.secret, detail["chat_path"])
        old = self.chat.get(self.cid)
        self.assertEqual(self.api.post(url + "/takeover").status_code, 403)
        self.assertEqual(self.api.post(url + "/takeover", headers=HEADERS).status_code, 200)
        self.assertEqual(self.api.post(url + "/takeover", headers=HEADERS).status_code, 200)
        case = self.chat.get(self.cid)
        self.assertEqual(case.proposal_version, old.proposal_version + 1)
        self.assertFalse(case.draft)
        self.assertIsNone(case.reminder_due_at)
        self.assertIsNone(self.say("yes"))
        self.assertFalse(self.posts)
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json={"template": "reviewing"}).status_code, 200)
        self.assertEqual(self.chat.history(self.cid)[-1].sender, "operator")
        self.assertTrue(self.say("STOP"))
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json={"template": "reviewing"}).status_code, 409)
        self.assertIsNone(self.api.get(url).json()["chat_path"])

    def test_account_filter_and_metrics(self):
        self.open_chat()
        self.login()
        response = self.api.get("/api/ops/cases", params={"state": "pending"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cases"], [])
        data = self.api.get("/api/ops/cases", params={"state": "waiting"}).json()
        self.assertEqual([row["id"] for row in data["cases"]], [self.cid])
        self.assertEqual(data["metrics"]["contacted"], 1)
        self.assertEqual(data["metrics"]["resolved"], 0)
        self.assertEqual(data["metrics"]["rescued_pct"], 0)
        with patch("ops_routes.configured_api_key", return_value="fictional-other-key"):
            self.assertEqual(self.api.get("/api/ops/cases/" + self.cid).status_code, 404)
            self.assertEqual(self.api.get("/api/ops/cases").json()["cases"], [])

    def test_first_desk_reply_counts_as_contact(self):
        from datetime import datetime, timezone

        from poll_ndrs import Report, save_reports

        save_reports(self.db, self.account, [
            Report("untouched", "parcel", "Demo", "fictional", self.reason, 1, datetime.now(timezone.utc), "ta"),
        ])
        self.login()
        record = self.api.get("/api/ops/cases").json()
        self.assertEqual(record["metrics"]["contacted"], 0)
        url = "/api/ops/cases/" + record["cases"][0]["id"]
        self.assertEqual(self.api.post(url + "/takeover", headers=HEADERS).status_code, 200)
        self.assertEqual(self.api.post(url + "/reply", headers=HEADERS, json={"template": "reviewing"}).status_code, 200)
        self.assertEqual(self.api.get("/api/ops/cases").json()["metrics"]["contacted"], 1)

    def test_resolved_only_counts_contacted_shipments(self):
        from datetime import datetime, timedelta, timezone

        from poll_ndrs import Report, save_reports

        self.login()
        attempted_at = datetime.now(timezone.utc) - timedelta(hours=4)
        for awb, contacted, minutes in (("contacted", True, 20), ("untouched", False, 90)):
            save_reports(self.db, self.account, [
                Report(awb, awb, "Demo", awb, self.reason, 1, attempted_at, "en"),
            ])
            if contacted:
                self.chat.start(awb)
            (cid,) = self.db.execute("""
                UPDATE ndr.conversations SET state='resolved', resolved_at=%s
                WHERE account_ref=%s AND ndr_id=%s RETURNING id
            """, (attempted_at + timedelta(minutes=minutes), self.account, awb)).fetchone()
            self.db.execute("""
                INSERT INTO ndr.actions
                    (conversation_id, account_ref, awb, proposal_version, kind, request_body, status)
                VALUES (%s,%s,%s,1,'reattempt','{}','succeeded')
            """, (cid, self.account, awb))

        response = self.api.get("/api/ops/cases")
        self.assertEqual(response.status_code, 200)
        metrics = response.json()["metrics"]
        self.assertEqual((metrics["contacted"], metrics["resolved"], metrics["median_minutes"]), (1, 1, 20))

    def test_shipments_are_counted_once_and_later_return_excludes_rescue(self):
        from datetime import timedelta

        from poll_ndrs import Report, save_reports

        self.open_chat()
        self.login()
        first = self.db.execute("""
            SELECT s.customer_ref,c.attempted_at FROM ndr.shipments s
            JOIN ndr.conversations c USING (account_ref, awb) WHERE c.id=%s
        """, (self.cid,)).fetchone()
        report = Report("later-report", "demo", "Demo", first[0], self.reason, 2,
                        first[1] + timedelta(minutes=60), "en")
        save_reports(self.db, self.account, [report])
        later, _ = self.chat.start(report.ndr_id)
        for cid, kind in ((self.cid, "reattempt"), (later, "rto")):
            self.db.execute("""
                UPDATE ndr.conversations SET state='resolved', resolved_at=attempted_at + interval '20 minutes'
                WHERE id=%s
            """, (cid,))
            self.db.execute("""
                INSERT INTO ndr.actions
                    (conversation_id, account_ref, awb, proposal_version, kind, request_body, status)
                VALUES (%s,%s,'demo',1,%s,'{}','succeeded')
            """, (cid, self.account, kind))
            metrics = self.api.get("/api/ops/cases").json()["metrics"]
            self.assertEqual((metrics["contacted"], metrics["resolved"], metrics["median_minutes"]), (1, 1, 20))
            self.assertEqual(metrics["rescued_pct"], 100 if kind == "reattempt" else 0)
        # An old success must not resolve a new attempt that falls in the window.
        self.db.execute("""
            UPDATE ndr.conversations SET attempted_at = now() - interval '31 days'
            WHERE account_ref=%s
        """, (self.account,))
        new = Report("latest-report", "demo", "Demo", first[0], self.reason, 3,
                     report.attempted_at, "en")
        save_reports(self.db, self.account, [new])
        self.chat.start(new.ndr_id)
        metrics = self.api.get("/api/ops/cases").json()["metrics"]
        self.assertEqual((metrics["contacted"], metrics["resolved"], metrics["rescued_pct"]), (1, 0, 0))
