"""Run the real browser endpoints with synthetic accounts and no live shipments."""
from contextlib import nullcontext
import os
from unittest.mock import patch, Mock
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient

from customer_chat import private_token, access
from main import app
from open_chat import link
from opt_out import ACK
from safety_flow import QUESTIONS, TEXT
from tests.sandbox_case import RouteCase


class PageTests(unittest.TestCase):
    def test_home_and_preview_never_wake_neon(self):
        with patch.dict(os.environ, POLLING_ENABLED="0", CHAT_WORKERS="0", EVAL_ENABLED="0"), \
                patch("customer_chat.database") as db, TestClient(app) as api:
            page = api.get("/")
            self.assertIn("Dellivery Assistant", page.text)
            self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
            for asset in ("chat.js", "chat.css", "mark.svg", "parcel.svg"):
                self.assertEqual(api.get("/web/" + asset).status_code, 200)
            for lang in ("en", "hi", "ta", "hinglish"):
                res = api.get("/api/chat/preview?reason=ADDRESS_ISSUE&language=" + lang)
                self.assertTrue(res.json()["opening"])
            formal = api.get("/api/chat/preview?reason=COD_NOT_READY&language=ta&brand=formal").json()
            self.assertEqual(formal["languages"], ["en", "hi"])
            self.assertEqual(formal["language"], "en")
            self.assertFalse(formal["prepaid"])
            self.assertTrue(formal["opening"].startswith("Good day."))
            for token in ("", str(uuid4()), "demo.short", "private.fake"):
                self.assertEqual(api.post("/api/chat/history", headers={"X-Chat-Token": token}).status_code, 403)
            db.assert_not_called()

    def test_private_links_are_bound_and_expire(self):
        cid = uuid4()
        with patch("customer_chat.configured_api_key", return_value="fake"):
            link = private_token(cid, "fake")
            self.assertEqual(access(link)[1], cid)
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):
                access(link.replace(cid.hex, uuid4().hex))
            with patch("customer_chat.time.time", return_value=9999999999), self.assertRaises(HTTPException):
                access(link)


class BrowserRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("customer_chat.database", lambda _: nullcontext(self.db)))
        self.remote_client = self.enterContext(patch("customer_chat.TMSClient"))
        self.model = self.api.app.state.model = Mock()
        self.model.choose.return_value = {"intent": "LATER", "date": None, "slot": None}

    def demo(self, reason="CUSTOMER_NOT_REACHABLE", language="en", brand="friendly"):
        res = self.api.post("/api/chat/demo", json=dict(reason=reason, language=language, brand=brand))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.headers = {"X-Chat-Token": data["token"]}
        self.addCleanup(self.cleanup, access(data["token"])[0])
        self.version = data["version"]
        self.assertEqual(len(data["messages"]), 1)
        self.assertEqual(res.headers["cache-control"], "no-store")
        return data

    def turn(self, text, status=200):
        res = self.api.post("/api/chat/messages", headers=self.headers,
                            json={"version": self.version, "text": text})
        self.assertEqual(res.status_code, status)
        data = res.json()
        if status == 200:
            self.version = data["version"]
        return data

    def history(self):
        return self.api.post("/api/chat/history", headers=self.headers).json()

    def test_slot_stale_confirmation_and_refresh(self):
        demo = self.demo()
        self.turn("Yes, I want it")
        self.turn(demo["dates"][1])
        self.assertEqual(self.turn("morning")["state"], "confirming")
        old = self.version
        self.turn("evening")
        new = self.version
        self.version = old
        self.turn("yes", 409)
        self.version = new
        self.assertEqual(self.turn("yes")["state"], "resolved")
        self.assertEqual(self.history()["state"], "resolved")
        self.remote_client.assert_not_called()
        self.model.choose.assert_not_called()

    def test_address_correction(self):
        self.demo("ADDRESS_ISSUE", "hi")
        for bad in ("12345", "111111"):
            self.assertEqual(self.turn(bad)["state"], "waiting")
        result = self.turn("600001")
        self.assertIn("600001", result["messages"][-1]["text"])
        self.assertEqual(self.history()["state"], "confirming")
        result = self.turn("हाँ")
        self.assertEqual(result["state"], "resolved")
        self.assertNotIn("600001", str(result))
        self.model.choose.assert_not_called()
        self.remote_client.assert_not_called()

    def test_prepaid_and_return_are_isolated(self):
        for reason, lang, request, yes in (
            ("COD_NOT_READY", "hinglish", "UPI link bhej do", "Haan"),
            ("CUSTOMER_REFUSED", "ta", "திருப்பி அனுப்புங்கள்", "ஆம்")):
            self.demo(reason, lang)
            self.assertEqual(self.turn(request)["state"], "confirming")
            self.assertEqual(self.turn(yes)["state"], "resolved")
        self.remote_client.assert_not_called()

    def test_formal_brand_rejects_payment_but_supports_reattempt_and_stop(self):
        demo = self.demo("COD_NOT_READY", "ta", "formal")
        self.assertEqual(demo["languages"], ["en", "hi"])
        self.assertFalse(demo["prepaid"])
        self.assertTrue(demo["messages"][0]["text"].startswith("Good day."))
        for text in ("pay online", "yes", "தமிழ்"):
            step = self.turn(text)
            self.assertEqual(step["state"], "waiting")
            self.assertEqual(step["language"], "en")
        self.assertEqual(self.turn(demo["dates"][0] + " evening")["state"], "confirming")
        result = self.turn("இனிமேல் எதுவும் அனுப்ப வேண்டாம்")
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["messages"][-1]["text"], ACK["ta"])
        self.assertEqual(self.turn("yes")["messages"], result["messages"])
        self.remote_client.assert_not_called()

    def test_all_four_languages_and_stop(self):
        for lang, phrase in (("en", "Could you come later?"), ("hinglish", "Thoda late aa sakte ho?"),
                             ("ta", "கொஞ்சம் தாமதமாக வர முடியுமா?"), ("hi", "थोड़ी देर बाद आ सकते हैं?")):
            self.demo("FUTURE_DELIVERY_REQUESTED", lang)
            response = self.turn(phrase)
            self.assertEqual(response["messages"][-1]["text"], QUESTIONS["LATER"][lang])
            self.assertEqual(response["topic"], "reattempt")
        result = self.turn("STOP")
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["messages"][-1]["text"], ACK["hi"])
        self.assertEqual(self.turn("STOP")["messages"], result["messages"])
        self.assertEqual(self.turn("yes")["messages"], result["messages"])
        self.remote_client.assert_not_called()

    def test_imported_case_needs_private_link(self):
        from eval_routes import latest_report
        from poll_ndrs import save_reports
        report, _ = latest_report(self.client, self.secret, "demo")
        save_reports(self.db, self.account, [report])
        url = link(self.db, self.secret, "demo")
        self.assertNotIn(self.secret, url)
        self.headers = {"X-Chat-Token": url.split("#")[1]}
        self.version = 0
        with patch("customer_chat.configured_api_key", return_value=self.secret):
            self.remote_client.return_value.__enter__.return_value = self.client
            self.assertEqual(self.history()["state"], "waiting")
            self.assertEqual(len(self.history()["messages"]), 1)
            self.assertEqual(self.turn("Human please")["messages"][-1]["text"], TEXT["handoff"]["en"])
        self.assertFalse(self.posts)
