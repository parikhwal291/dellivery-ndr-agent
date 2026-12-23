"""Sandbox HTTP client. The caller owns customer consent and saved write keys."""

from collections import deque
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import logging
import random
import re
from threading import Lock
from time import monotonic, sleep
from typing import Iterator

import httpx

# Default httpx info logs include the full URL (tracking number or pincode).
for _logger in ("httpx", "httpcore", "uvicorn.access"):
    logging.getLogger(_logger).setLevel(logging.WARNING)

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net/v1/"
MAX_ATTEMPTS = 3
IST = timezone(timedelta(hours=5, minutes=30))
ACTION_FIELDS = {
    "reattempt": {"date", "slot", "note"},
    "address": {"line1", "landmark", "city", "pincode"},
    "payment-mode": {"mode"},
    "rto": {"reason"},
    "opt-out": set(),
}


class TMSError(Exception):
    """Safe to display. Never include request URLs, headers or response bodies."""


class WriteUnverified(TMSError):
    """The TMS might have saved the change. Check the shipment before retrying."""


class TMSRejected(TMSError):
    """The server explicitly refused the request."""


class RequestBudget:
    """One rolling minute of request starts for a single sandbox key."""

    def __init__(self):
        self.starts = deque()
        self.background = deque()
        self.paused_until = 0.0
        self.lock = Lock()

    def pause(self, seconds: float) -> None:
        with self.lock:
            self.paused_until = max(self.paused_until, monotonic() + seconds)

    def acquire(self, background: bool) -> None:
        while True:
            with self.lock:
                now = monotonic()
                for queue in (self.starts, self.background):
                    while queue and queue[0] <= now - 60:
                        queue.popleft()
                ready = self.paused_until
                if len(self.starts) >= 30:
                    ready = max(ready, self.starts[0] + 60)
                if background and len(self.background) >= 10:
                    ready = max(ready, self.background[0] + 60)
                if ready <= now:
                    self.starts.append(now)
                    if background:
                        self.background.append(now)
                    return
            # A waiting poll must leave the lock free for customer requests.
            sleep(ready - now)


_budgets: dict[bytes, RequestBudget] = {}
_budgets_lock = Lock()


def _budget_for(key: str) -> RequestBudget:
    # Share the limit across clients in our single process without retaining keys.
    fingerprint = sha256(key.encode()).digest()
    with _budgets_lock:
        if fingerprint not in _budgets:
            _budgets[fingerprint] = RequestBudget()
        return _budgets[fingerprint]


def _retry_delay(header: str | None, attempt: int) -> float:
    if header:
        if header.isascii() and header.isdecimal():
            return int(header)
        try:
            deadline = parsedate_to_datetime(header)
            return max(0, (deadline - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return 2 ** attempt + random.uniform(0, 0.25)


def _shipment_path(awb: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", awb):
        raise ValueError("Invalid shipment number.")
    return f"shipments/{awb}"


def validate_action(kind: str, payload: dict) -> date | None:
    if kind not in ACTION_FIELDS or not isinstance(payload, dict) or payload.keys() != ACTION_FIELDS[kind]:
        raise ValueError("Unknown action or incorrect request fields.")
    if not all(isinstance(value, str) for value in payload.values()):
        raise ValueError("Expected text fields for the shipment update.")
    if kind == "payment-mode" and payload["mode"] != "prepaid":
        raise ValueError("Only prepaid switches are supported.")
    if kind == "address" and not re.fullmatch(r"[0-9]{6}", payload["pincode"]):
        raise ValueError("Expected a six-digit pincode.")
    if kind == "reattempt":
        if payload["slot"] not in ("morning", "afternoon", "evening"):
            raise ValueError("Invalid delivery slot.")
        try:
            requested = date.fromisoformat(payload["date"])
        except ValueError:
            raise ValueError("Expected a YYYY-MM-DD delivery date.") from None
        if requested.isoformat() != payload["date"] or requested.weekday() == 6:
            raise ValueError("Expected a YYYY-MM-DD delivery date excluding Sundays.")
        return requested
    return None


def check_delivery_window(delivery_date: date) -> None:
    days_ahead = (delivery_date - datetime.now(IST).date()).days
    if not 0 <= days_ahead <= 3:
        raise ValueError("Delivery must be today through three days ahead in India.")


class TMSClient:
    def __init__(self, api_key: str, *, transport: httpx.BaseTransport | None = None):
        if not api_key or not api_key.isascii() or not api_key.isprintable() or " " in api_key:
            raise ValueError("Invalid TMS key.")
        self._budget = _budget_for(api_key)
        self.account_ref = sha256(api_key.encode()).hexdigest()
        self._http = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            transport=transport,
            timeout=10,
            follow_redirects=False,
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self._http.close()

    def _request(self, path: str, *, params=None, background=False, body=None,
                 key=None, delivery_date: date | None = None, before_send=None) -> dict:
        writing = body is not None
        headers = {}
        if writing:
            if not isinstance(key, str) or not re.fullmatch(r"[!-~]+", key):
                raise ValueError("A saved idempotency key is required.")
            headers = {"Idempotency-Key": key, "Content-Type": "application/json"}

        for attempt in range(MAX_ATTEMPTS):
            self._budget.acquire(background)
            if delivery_date is not None:
                # A rate-limit wait can cross midnight in India.
                check_delivery_window(delivery_date)
            if before_send:
                before_send()
            try:
                response = self._http.request(
                    "POST" if writing else "GET", path, params=params, headers=headers, content=body
                )
            except httpx.TransportError:
                response = None

            if response is not None and response.status_code == 429:
                self._budget.pause(_retry_delay(response.headers.get("Retry-After"), attempt))
                continue

            if response is None or response.is_server_error or response.status_code == 408:
                if writing:
                    # A lost response is different from a rejected write. The action
                    # handler must read the timeline before replaying the saved key.
                    raise WriteUnverified("Shipment update needs verification.")
                if attempt + 1 < MAX_ATTEMPTS:
                    sleep(_retry_delay(None, attempt))
                continue

            if response.is_client_error:
                raise TMSRejected(f"TMS returned HTTP {response.status_code}.")
            if not response.is_success:
                raise TMSError(f"TMS returned HTTP {response.status_code}.")
            if writing and response.status_code == 204:
                return {}
            try:
                result = response.json()
            except ValueError:
                result = None
            if not isinstance(result, dict) or response.status_code == 202:
                if writing:
                    raise WriteUnverified("Shipment update needs verification.")
                raise TMSError("Unexpected TMS response.")
            return result

        raise TMSError("TMS request limit or temporary failure. Try again later.")

    def ndr_pages(self, *, status: str = "open", awb: str | None = None) -> Iterator[list[dict]]:
        """Fetch one page at a time. A targeted shipment lookup gets foreground priority."""
        if status not in ("open", "closed"):
            raise ValueError("Expected open or closed reports.")
        params = {"status": status, "per_page": 50, "page": 1}
        if awb is not None:
            _shipment_path(awb)
            params["awb"] = awb

        seen = set()
        while True:
            page = self._request("ndr", params=params, background=awb is None)
            rows = page.get("data")
            if not isinstance(rows, list) or "next_page" not in page:
                raise TMSError("Invalid NDR page.")
            next_page = page["next_page"]
            if next_page is not None and (type(next_page) is not int or next_page <= params["page"]):
                raise TMSError("Invalid next page number.")
            reports = []
            for row in rows:
                if not isinstance(row, dict) or not all(
                    isinstance(row.get(field), str) and row[field] for field in ("ndr_id", "awb")
                ):
                    raise TMSError("Incomplete NDR record.")
                if awb is not None and row["awb"] != awb:
                    raise TMSError("Shipment lookup returned an unrelated report.")
                if row["ndr_id"] not in seen:
                    reports.append(row)
                    seen.add(row["ndr_id"])
            yield reports
            if next_page is None:
                return
            params["page"] = next_page

    def shipment(self, awb: str) -> dict:
        shipment = self._request(_shipment_path(awb))
        if shipment.get("awb") != awb or not isinstance(shipment.get("timeline"), list):
            raise TMSError("Invalid shipment response.")
        return shipment

    def serviceable(self, pincode: str) -> bool:
        if not re.fullmatch(r"[0-9]{6}", pincode):
            return False
        result = self._request(f"pincodes/{pincode}")
        if str(result.get("pincode")) != pincode or not all(
            isinstance(result.get(field), bool) for field in ("valid", "serviceable")
        ):
            raise TMSError("Invalid serviceability response.")
        return result["valid"] and result["serviceable"]

    def write_action(self, awb: str, kind: str, payload: dict, *, idempotency_key: str,
                     before_send=None) -> dict:
        """Submit a previously validated, saved action. Replays must use the same saved row."""
        delivery_date = validate_action(kind, payload)
        body = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
        path = f"{_shipment_path(awb)}/{kind}"
        return self._request(path, body=body, key=idempotency_key, delivery_date=delivery_date,
                             before_send=before_send)
