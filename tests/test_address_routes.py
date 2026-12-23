"""Real judge requests against a fictional account and a simulated TMS."""
import json

import httpx

from tests.sandbox_case import RouteCase


class AddressRouteTests(RouteCase):
    reason = "ADDRESS_ISSUE"
    remark = "Pincode mismatch"
    accept = True

    def setUp(self):
        super().setUp()
        self.address = {"line1": "Flat 8, Demo Road", "city": "Demo City",
                        "landmark": "Old Tower", "pincode": "100000"}
        self.lookups = []

    def respond(self, request):
        path = request.url.path
        if path.endswith("/ndr"):
            response = super().respond(request).json()
            if response["data"]:
                response["data"][0].update(address=self.address, courier_remark=self.remark)
            return httpx.Response(200, json=response)
        if "/pincodes/" in path:
            pin = path.split("/")[-1]
            self.lookups.append(pin)
            return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": pin != "111111"})
        if request.method == "GET":
            shipment = super().respond(request).json()
            shipment["address"] = self.address
            if self.attempts and self.accept:
                shipment["timeline"].append({"event": "ADDRESS_UPDATED"})
            return httpx.Response(200, json=shipment)
        self.assertEqual(path, "/v1/shipments/demo/address")
        self.attempts.append(request.headers["Idempotency-Key"])
        if self.accept:
            self.address = json.loads(request.content)
        raise httpx.ReadTimeout("no response")

    def test_pin_correction_confirmation_and_lost_success(self):
        self.assertIn("six-digit", self.open_chat()[0]["text"])
        self.assertIn("six-digit", self.say("Full address: Flat 9, Demo Street, near Park, 12345"))
        self.assertEqual(self.lookups, [])
        self.assertIn("can't deliver", self.say("111111"))
        self.assertIn("Demo City", self.say("Sorry, it is 123456"))
        self.assertIn("New Tower", self.say("Landmark: New Tower"))
        self.assertEqual(self.attempts, [])
        self.assertIn("updated", self.say("Yes"))
        self.assertEqual(self.address, {"line1": "Flat 9, Demo Street", "landmark": "New Tower",
                                        "city": "Demo City", "pincode": "123456"})
        self.assertIsNone(self.say("Yes"))
        self.assertEqual(len(self.attempts), 1)
        self.assertEqual(self.chat.get(self.cid).state, "resolved")
        for token in ("Demo Street", "New Tower", "123456", "Demo City"):
            self.assertNotIn(token, repr(self.chat.history(self.cid)))

    def test_switch_to_return_invalidates_address_consent(self):
        self.open_chat()
        self.assertIn("123456", self.say("123456"))
        self.say("return it")
        self.assertEqual(self.chat.get(self.cid).draft["kind"], "rto")
        self.say("no")
        self.assertEqual(self.attempts, [])
        self.assertNotEqual(self.chat.get(self.cid).state, "confirming")

    def test_unverified_landmark_write_remains_pending_until_verified(self):
        self.remark = "Could not locate, landmark needed"
        self.accept = False
        self.assertIn("landmark", self.open_chat()[0]["text"])
        self.assertIn("New Park", self.say("New Park"))
        self.assertIn("checking", self.say("yes"))
        self.assertEqual(len(self.attempts), 3)
        self.assertEqual(len(set(self.attempts)), 1)
        self.assertEqual(self.chat.get(self.cid).state, "pending")
        self.address["landmark"] = "New Park"
        self.accept = True
        self.report_closed = True
        self.assertIn("updated", self.open_chat()[0]["text"])
        self.assertEqual(len(self.attempts), 3)
