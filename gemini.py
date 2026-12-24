"""Optional question selector. No access to shipments, chat history or tools."""
from collections import deque
from pathlib import Path
import os
from threading import Lock
from time import monotonic

from dotenv import dotenv_values
import httpx
from privacy import approved_signal


MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
PROMPT = (
    "Select the most helpful delivery clarification. Return exactly one label. "
    "DATE for any named weekday (e.g. next friday) or NEXT_WEEK. "
    "LATER for a request to arrive later in the day. AFTER_LUNCH for afternoon "
    "or evening after a meal. "
    "OTHER_DAY asks for an alternative when a day is refused. "
    "Use UNSURE if unclear. Customer timing signal: "
)


def compatible(signal, label):
    """Reject unrelated questions even when the label is well formed."""
    if label == "DATE":
        return True  # Asking for an exact date is safe for all timing signals.
    if label == "OTHER_DAY":
        return any(word in signal.split() for word in ("mat", "मत", "வேண்டாம்"))
    return label in ("LATER", "AFTER_LUNCH") and signal.endswith(" " + label)


class Budget:
    """Small rolling windows for one Render process. Never queue a customer."""
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.calls = deque()
        self.lock = Lock()
        self.resume = 0

    def reserve(self):
        with self.lock:
            now = self.clock()
            while self.calls and now - self.calls[0] >= 86400:
                self.calls.popleft()
            if (now < self.resume or len(self.calls) >= 400
                    or (len(self.calls) >= 12 and now - self.calls[-12] < 60)):
                return False
            self.calls.append(now)
            return True

    def pause(self, delay):
        with self.lock:
            self.resume = max(self.resume, self.clock() + delay)


class Gemini:
    def __init__(self, key, *, transport=None, budget=None):
        self._key = key
        self.transport = transport
        self.budget = budget or Budget()

    def choose(self, signal):
        # Independently restrict the provider boundary to known, non-personal signals.
        if not self._key or not approved_signal(signal) or not self.budget.reserve():
            return None
        try:
            with httpx.Client(timeout=5, transport=self.transport, follow_redirects=False) as client:
                response = client.post(URL, headers={
                    "x-goog-api-key": self._key, "Api-Revision": "2026-05-20",
                }, json={"model": MODEL, "input": PROMPT + signal, "store": False,
                         "generation_config": {"max_output_tokens": 256}})
            if response.status_code == 429:
                delay = response.headers.get("Retry-After", "")
                self.budget.pause(max(60, int(delay)) if delay.isdecimal() else 60)
                return None
            if response.status_code != 200:
                return None
            data = response.json()
            if data["status"] != "completed":
                return None
            output, = [step for step in data["steps"] if step["type"] == "model_output"]
            part, = output["content"]
            if part["type"] == "text" and isinstance(part["text"], str):
                label = part["text"].strip()
                return label if compatible(signal, label) else None
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
            return None
        return None


def configured_model():
    if os.getenv("GEMINI_ENABLED") != "1":
        return None
    key = os.getenv("GEMINI_API_KEY") or dotenv_values(
        Path(__file__).with_name(".env"), interpolate=False).get("GEMINI_API_KEY")
    return Gemini(key.strip()) if key and key.strip() else None
