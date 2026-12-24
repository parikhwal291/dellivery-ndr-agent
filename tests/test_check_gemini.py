import json
import unittest

import httpx

from check_gemini import check


class GeminiCheckTests(unittest.TestCase):
    def test_no_request_without_key_and_confirmation(self):
        transport = httpx.MockTransport(lambda _: self.fail("Unexpected request"))
        self.assertIn("Missing", check("", free_tier_confirmed=True, transport=transport))
        self.assertIn("No request", check("fake-key", transport=transport))

    def test_one_fixed_request(self):
        calls = []

        def respond(request):
            calls.append(request.method)
            self.assertEqual(str(request.url), "https://generativelanguage.googleapis.com/v1beta/interactions")
            self.assertEqual(request.headers["x-goog-api-key"], "fake-key")
            self.assertEqual(json.loads(request.content), {
                "model": "gemini-3.5-flash-lite", "input": "Reply with only the word OK.", "store": False})
            return httpx.Response(200, json={"status": "completed"})

        self.assertIsNone(check("fake-key", free_tier_confirmed=True, transport=httpx.MockTransport(respond)))
        self.assertEqual(calls, ["POST"])

    def test_failures_never_echo_provider_details_or_retry(self):
        for status in (200, 307, 400, 401, 403, 404, 429, 500, None):
            calls = []

            def respond(request):
                calls.append(1)
                if status is None:
                    raise httpx.ReadTimeout("fake-key")
                return httpx.Response(status, json={"error": "fake-key"},
                                      headers={"Location": "https://example.invalid/"})

            with self.subTest(status=status):
                error = check("fake-key", free_tier_confirmed=True, transport=httpx.MockTransport(respond))
                self.assertTrue(error)
                self.assertNotIn("fake-key", error)
                self.assertEqual(len(calls), 1)
