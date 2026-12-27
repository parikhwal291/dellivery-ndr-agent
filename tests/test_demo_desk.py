import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from main import app

ROOT = "/api/demo-desk"


class DemoDeskTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, POLLING_ENABLED="0", CHAT_WORKERS="0",
                                    EVAL_ENABLED="0", GEMINI_ENABLED="0"))
        self.api = self.enterContext(TestClient(app, headers={"X-Desk-Request": "1"}))
        os.environ["EVAL_ENABLED"] = "1"
        for name in ("database.psycopg.connect", "ops_routes.private_token",
                     "tms_client.TMSClient.__init__", "gemini.Gemini.choose"):
            stub = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(stub.assert_not_called)
        self.headers = self.start()

    def start(self):
        r = self.api.post(ROOT + "/start")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("desk_session", r.cookies)
        return {"X-Demo-Desk": r.json()["token"]}

    def test_no_staff_chat_or_external_routes_even_with_other_credentials(self):
        self.api.cookies.set("desk_session", "fictional-staff")
        app.state.desk.sessions["fictional-staff"] = float("inf")
        cid = str(uuid4())
        for path in ("/api/ops/session", "/api/ops/cases", "/api/ops/cases/" + cid):
            self.assertEqual(self.api.get(path, headers=self.headers).status_code, 403)
        for path in ("/api/ops/cases/" + cid + "/takeover", "/api/ops/cases/" + cid + "/reply",
                     "/api/chat/history", "/api/chat/messages", "/api/chat/demo",
                     "/api/eval/conversations", "/api/eval/conversations/" + cid + "/messages"):
            self.assertEqual(self.api.post(path, headers={**self.headers, "X-Chat-Token": "private.test"},
                                           json={"text": "yes"}).status_code, 403)

    def test_demo_token_cannot_substitute_for_staff_or_private_link(self):
        token = self.headers["X-Demo-Desk"]
        self.api.cookies.set("desk_session", token)
        self.assertEqual(self.api.get("/api/ops/cases").status_code, 401)
        self.assertEqual(self.api.post("/api/chat/history", headers={"X-Chat-Token": token}).status_code, 403)
        with patch("demo_desk.monotonic", return_value=float("inf")):
            self.assertEqual(self.api.get(ROOT + "/cases", headers=self.headers).status_code, 401)

    def test_case_ids_are_local_and_logout_revokes_access(self):
        url = ROOT + "/cases"
        self.assertEqual(self.api.get(url).status_code, 401)
        other = self.start()
        case = self.api.get(url, headers=self.headers).json()["cases"][0]
        path = url + "/" + case["id"]
        for foreign in (path, url + "/" + str(uuid4())):
            self.assertEqual(self.api.get(foreign, headers=other).status_code, 404)
            for action in ("takeover", "stop", "reply"):
                self.assertEqual(self.api.post(foreign + "/" + action, headers=other,
                                               json={"text": "hello"}).status_code, 404)
        self.api.post(ROOT + "/logout", headers=self.headers)
        self.assertEqual(self.api.get(path, headers=self.headers).status_code, 401)
        self.assertEqual(self.api.get(url, headers=other).status_code, 200)

    def test_filters_takeover_reply_and_stop(self):
        self.api.headers.update(self.headers)
        url = ROOT + "/cases"
        data = self.api.get(url + "?reason=ADDRESS_ISSUE&state=waiting&days=1").json()
        self.assertEqual(len(data["cases"]), 1)
        self.assertGreater(data["metrics"]["contacted"], 1)
        path = url + "/" + data["cases"][0]["id"]
        self.assertFalse(self.api.get(path).json().get("chat_path"))
        def reply(text):
            return self.api.post(path + "/reply", json={"text": text}).status_code
        self.assertEqual(reply("hello"), 409)
        self.assertEqual(self.api.post(path + "/takeover").status_code, 200)
        self.assertEqual(reply("I promise a refund"), 422)
        self.assertEqual(reply("Which gate?"), 200)
        self.assertEqual(self.api.get(path).json()["messages"][-1]["text"], "Which gate?")
        for _ in range(2):
            self.assertEqual(self.api.post(path + "/stop").status_code, 200)
        self.assertEqual(reply("hello"), 409)
        self.assertEqual(self.api.post(path + "/takeover").status_code, 409)
        detail = self.api.get(path).json()
        self.assertEqual(detail["state"], "blocked")
        self.assertEqual([m["text"] for m in detail["messages"]].count("STOP"), 1)
        self.assertEqual(detail["events"][0]["event_code"], "opted_out")
        self.assertEqual(len(self.api.get(url + "?state=blocked").json()["cases"]), 1)
