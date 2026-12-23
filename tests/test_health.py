import os
from threading import Event
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


class HealthTest(unittest.TestCase):
    @patch.dict(os.environ, POLLING_ENABLED="0", EVAL_ENABLED="0")
    @patch("main.poll_forever")
    def test_health_returns_ok(self, poll):
        with TestClient(app) as client:
            response = client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        poll.assert_not_called()

    @patch.dict(os.environ, POLLING_ENABLED="1")
    def test_one_worker_starts_and_stops_independently_of_health_requests(self):
        started = Event()

        def fake_worker(stop, **options):
            started.set()
            stop.wait(5)

        with patch("main.poll_forever", side_effect=fake_worker) as poll, \
                patch("main.configured_api_key", return_value="fake"), \
                patch("main.OutreachQueue.run"), \
                patch("main.RetryQueue.run"):
            with TestClient(app) as client:
                self.assertTrue(started.wait(2))
                for _ in range(9):
                    self.assertEqual(client.get("/health").json(), {"status": "ok"})
            poll.assert_called_once()
            self.assertTrue(poll.call_args.args[0].is_set())
