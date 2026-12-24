"""Interpret reviewed timing signals. No access to shipments, history or tools."""
from collections import deque
from datetime import date
import json
from pathlib import Path
import os
from threading import Lock
from time import monotonic

from dotenv import dotenv_values
import httpx
from openings import delivery_dates
from privacy import approved_signal, clock_signal


MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
PROMPT = (
    "Select a delivery timing intent and return JSON with intent, date and slot. "
    "DATE for any named weekday (e.g. next friday) or NEXT_WEEK. "
    "LATER for a later arrival. AFTER_LUNCH for after a meal. "
    "OTHER_DAY asks for an alternative when a day is refused. "
    "PROPOSE for a DAY n AT hh:00 only when that day is among the offered dates. "
    "Convert hours 06–11 to morning, 12–16 to afternoon, 17–21 to evening. "
    "Use UNSURE when ambiguous or outside those hours. Date (YYYY-MM-DD) and slot are null "
    "unless intent is PROPOSE. "
)
RESPONSE_FORMAT = {
    "type": "text", "mime_type": "application/json",
    "schema": {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["DATE", "LATER", "AFTER_LUNCH", "OTHER_DAY", "PROPOSE", "UNSURE"]},
            "date": {"type": ["string", "null"]},
            "slot": {"anyOf": [{"type": "string", "enum": ["morning", "afternoon", "evening"]}, {"type": "null"}]},
        },
        "required": ["intent", "date", "slot"],
        "additionalProperties": False,
    },
}


def compatible(signal, label):
    """Reject unrelated questions even when the label is well formed."""
    if label == "DATE":
        return True  # Asking for an exact date is safe for all timing signals.
    if label == "OTHER_DAY":
        return any(word in signal.split() for word in ("mat", "मत", "வேண்டாம்"))
    return label in ("LATER", "AFTER_LUNCH") and signal.endswith(" " + label)


def validated_timing(signal: str, result, today: date | None = None):
    """Require exact keys, a supported interpretation and the customer's evidence."""
    if not isinstance(result, dict) or set(result) != {"intent", "date", "slot"}:
        return None
    label = result["intent"]
    if label != "PROPOSE":
        if result["date"] is None and result["slot"] is None and compatible(signal, label):
            return result
        return None
    clock = clock_signal(signal)
    if clock is None or today is None:
        return None
    day, hour = clock
    expected = next((candidate.isoformat() for candidate in delivery_dates(today) if candidate.day == day), None)
    slot = ("morning" if 6 <= hour < 12 else "afternoon" if 12 <= hour < 17
            else "evening" if 17 <= hour <= 21 else None)
    if expected and slot and result["date"] == expected and result["slot"] == slot:
        return result
    return None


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

    def choose(self, signal, *, today=None):
        # Independently restrict the provider boundary to known, non-personal signals.
        if not self._key or not approved_signal(signal) or not self.budget.reserve():
            return None
        try:
            dates = ", ".join(day.isoformat() for day in delivery_dates(today)) if today else ""
            with httpx.Client(timeout=5, transport=self.transport, follow_redirects=False) as client:
                response = client.post(URL, headers={
                    "x-goog-api-key": self._key, "Api-Revision": "2026-05-20",
                }, json={"model": MODEL, "input": f"{PROMPT}Offered dates: {dates}. Customer timing signal: {signal}",
                         "store": False, "response_format": RESPONSE_FORMAT,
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
                return validated_timing(signal, json.loads(part["text"]), today)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError, IndexError):
            return None
        return None


def configured_model():
    if os.getenv("GEMINI_ENABLED") != "1":
        return None
    key = os.getenv("GEMINI_API_KEY") or dotenv_values(
        Path(__file__).with_name(".env"), interpolate=False).get("GEMINI_API_KEY")
    return Gemini(key.strip()) if key and key.strip() else None
