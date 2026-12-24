"""Check the exact public judge interface, including transitions between delivery flows."""
from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx

from main import app
from tests.sandbox_case import RouteCase
from tms_client import IST, TMSClient


class ContractTests(unittest.TestCase):
    def test_disabled_or_invalid_requests_never_call_tms(self):
        with patch.dict(os.environ, POLLING_ENABLED="0", EVAL_ENABLED="0"), \
                patch("eval_routes.TMSClient") as client, patch("eval_routes.database") as db, \
                TestClient(app) as api:
            path = "/api/eval/conversations"
            url = f"{path}/{uuid4()}/messages"
            for endpoint in (path, url):
                self.assertEqual(api.post(endpoint, json={}).status_code, 404)
            with patch.dict(os.environ, EVAL_ENABLED="1"):
                invalid = api.post(path, json={"awb": "../demo", "tms_api_key": "fictional-secret"})
                self.assertEqual(invalid.status_code, 422)
                self.assertNotIn("fictional-secret", invalid.text)
                self.assertEqual(api.post(url, json={"text": "   "}).status_code, 422)
                self.assertEqual(api.post(url, json={"text": "bad\x00input"}).status_code, 422)
                self.assertEqual(api.post(url, json={"text": "yes"}).status_code, 404)
            client.assert_not_called()
            db.assert_not_called()

    def test_response_schemas_match_judge_fields(self):
        spec = app.openapi()
        schemas = spec["components"]["schemas"]
        for suffix, expected in (("", {"conversation_id", "messages"}), ("/{id}/messages", {"messages"})):
            post = spec["paths"]["/api/eval/conversations" + suffix]["post"]
            schema = post["responses"]["200"]["content"]["application/json"]["schema"]
            result = schemas[schema["$ref"].split("/")[-1]]
            self.assertEqual(set(result["required"]), expected)
            item = result["properties"]["messages"]["items"]
            self.assertEqual(schemas[item["$ref"].split("/")[-1]]["required"], ["text"])


class JudgeRouteTests(RouteCase):
    reason = "COD_NOT_READY"

    def respond(self, request):
        self.assertTrue(request.headers.get("Authorization") == "Bearer " + self.secret)
        self.assertEqual(request.url.path, "/v1/ndr")
        self.assertEqual(request.url.params["awb"], "demo")
        self.assertEqual(request.url.params["status"], "open")
        if request.url.params["page"] == "1":
            return httpx.Response(200, json={"next_page": 2, "data": []})
        data = super().respond(request).json()
        current = data["data"][0]
        data["data"].insert(0, dict(current, ndr_id="older", attempt_no=1,
                                    reason_code="ADDRESS_ISSUE"))
        current["attempt_no"] = 2
        data["data"].append(dict(current, ndr_id="closed", attempt_no=3,
                                 status="closed", reason_code="CUSTOMER_REFUSED"))
        return httpx.Response(200, json=data)

    def test_scoped_paginated_start_duplicate_and_reconnect(self):
        self.assertIn("online", self.open_chat()[0]["text"])
        original = self.cid
        self.assertEqual(self.open_chat(), [])
        self.assertEqual(self.cid, original)
        self.assertIn("payment link", self.say("Online"))
        self.api.app.state.sessions.clear()
        self.assertEqual(self.open_chat(), [])
        self.assertEqual(self.cid, original)
        self.assertEqual(self.chat.get(original).draft["kind"], "payment-mode")
        self.assertEqual(sum(m.kind == "opening" for m in self.chat.history(original)), 1)

    def test_switch_from_prepaid_to_explicit_date(self):
        self.open_chat()
        self.say("pay online")
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        question = self.say(day.strftime("%d/%m") + " evening")
        self.assertIn(day.strftime("%d/%m/%Y"), question)
        self.assertEqual(self.chat.get(self.cid).draft["kind"], "reattempt")

    def test_same_shipment_number_different_accounts(self):
        self.open_chat()
        original_cid, original_secret = self.cid, self.secret
        self.secret = uuid4().hex
        with TMSClient(self.secret, transport=self.transport) as other:
            self.addCleanup(self.cleanup, other.account_ref)
        self.open_chat()
        self.assertNotEqual(self.cid, original_cid)
        self.assertEqual(self.chat.history(self.cid), [])
        self.assertIn("payment link", self.say("pay online"))
        self.assertEqual(self.chat.get(original_cid).draft, {})
        self.cid, self.secret = original_cid, original_secret
        self.assertIn("return", self.say("return it"))
        self.assertEqual(self.chat.get(original_cid).draft["kind"], "rto")
