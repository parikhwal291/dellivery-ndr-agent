"""Import open NDRs. Only the configured worker can start new web chats."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from itertools import islice
import logging
import os
from pathlib import Path
from threading import Event
from time import monotonic

from dotenv import dotenv_values
import psycopg

from address_flow import initial_address
from conversations import Conversations
from database import connect_database
from tms_client import TMSClient, TMSError


POLL_SECONDS = 20 * 60
logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Report:
    """Only these fields enter the database and the in-memory comparison."""

    ndr_id: str
    awb: str
    brand: str
    customer_ref: str
    reason_code: str
    attempt_no: int
    attempted_at: datetime
    language: str | None

    @classmethod
    def from_tms(cls, row: dict, api_key: str):
        customer = row["customer"]
        phone = "".join(ch for ch in str(customer["phone"]) if ch.isdecimal())
        if len(phone) == 12 and phone.startswith("91"):
            phone = phone[2:]
        if len(phone) != 10:
            raise ValueError("Missing customer identifier.")
        # Match the same customer across shipments without storing their phone.
        customer_ref = hmac.digest(api_key.encode(), phone.encode(), "sha256").hex()
        language = customer.get("preferred_language")
        attempted_at = datetime.fromisoformat(row["attempted_at"])
        if attempted_at.tzinfo is None:
            raise ValueError("Missing time zone.")
        return cls(
            row["ndr_id"], row["awb"], row["brand"], customer_ref,
            row["reason_code"], row["attempt_no"], attempted_at,
            language if language in ("en", "hi", "hinglish", "ta") else None,
        )


def load_reports(db, account: str) -> dict[str, Report]:
    rows = db.execute("""
        SELECT c.ndr_id, c.awb, s.brand, s.customer_ref, c.reason_code,
               c.attempt_no, c.attempted_at, c.language
        FROM ndr.conversations c
        JOIN ndr.shipments s USING (account_ref, awb)
        WHERE c.account_ref = %s
    """, (account,))
    return {row[0]: Report(*row) for row in rows}


def save_reports(db, account: str, reports: list[Report]) -> None:
    """Commit shipments, cases and timeline entries together for this batch."""
    with db.transaction(), db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO ndr.shipments AS s (account_ref, awb, brand, customer_ref)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (account_ref, awb) DO UPDATE SET brand = EXCLUDED.brand
            WHERE s.customer_ref = EXCLUDED.customer_ref
        """, [(account, r.awb, r.brand, r.customer_ref) for r in reports])
        if cursor.rowcount != len(reports):
            raise ValueError("Shipment customer changed. Review before importing.")

        # Preserve the conversation ID, progress, operator, timers and chosen language.
        cursor.executemany("""
            WITH saved AS (
                INSERT INTO ndr.conversations AS c
                    (account_ref, awb, ndr_id, reason_code, attempt_no, attempted_at, language)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (account_ref, ndr_id) DO UPDATE SET
                    reason_code = EXCLUDED.reason_code,
                    attempt_no = EXCLUDED.attempt_no,
                    attempted_at = EXCLUDED.attempted_at,
                    language = CASE WHEN c.state = 'new' THEN EXCLUDED.language ELSE c.language END
                WHERE c.awb = EXCLUDED.awb AND (
                    (c.reason_code, c.attempt_no, c.attempted_at) IS DISTINCT FROM
                    (EXCLUDED.reason_code, EXCLUDED.attempt_no, EXCLUDED.attempted_at)
                    OR (c.state = 'new' AND c.language IS DISTINCT FROM EXCLUDED.language)
                )
                RETURNING id
            )
            INSERT INTO ndr.timeline_events (conversation_id, event_code)
            SELECT id, 'ndr_synced' FROM saved
        """, [
            (account, r.awb, r.ndr_id, r.reason_code, r.attempt_no, r.attempted_at, r.language)
            for r in reports
        ])


class NDRPoller:
    def __init__(self, api_key: str, *, google_dns: bool = False, outreach=None,
                 start_at: datetime | None = None):
        self.api_key = api_key
        self.account = sha256(api_key.encode()).hexdigest()
        self.google_dns = google_dns
        self.outreach = outreach
        self.start_at = start_at
        self.known: dict[str, Report] | None = None
        self.last_success: float | None = None

    def scan(self, *, max_pages: int | None = None, stop: Event | None = None) -> tuple[int, int]:
        if self.known is None:
            with connect_database(google_dns=self.google_dns) as db:
                self.known = load_reports(db, self.account)

        scanned = changed = 0
        with TMSClient(self.api_key) as client:
            for page in islice(client.ndr_pages(), max_pages):
                if stop is not None and stop.is_set():
                    return scanned, changed
                scanned += len(page)
                changed += self._sync_page(page)
                if stop is not None and stop.is_set():
                    return scanned, changed
        if max_pages is None:
            self.last_success = monotonic()
        return scanned, changed

    def _sync_page(self, page: list[dict]) -> int:
        batch = []
        openings = []
        now = datetime.now(timezone.utc)
        for row in page:
            report = Report.from_tms(row, self.api_key)
            previous = self.known.get(report.ndr_id)
            if previous and previous.awb != report.awb:
                raise ValueError("NDR shipment changed. Review before importing.")
            if previous != report:
                batch.append(report)
            # A correction to a backlog record must never turn it into new outreach.
            if (previous is None and self.outreach is not None and self.start_at is not None
                    and self.start_at <= report.attempted_at <= now):
                openings.append((report.ndr_id, row))
        if not batch:
            return 0
        timers = []
        # Import, opening and durable deadlines succeed or roll back together.
        with connect_database(google_dns=self.google_dns) as db, db.transaction():
            save_reports(db, self.account, batch)
            chat = Conversations(db, self.account)
            for ndr_id, row in openings:
                cid, text = chat.start(ndr_id, courier_remark=row.get("courier_remark"),
                                       initial_draft=initial_address(row))
                if text:
                    timers.append((cid, chat.get(cid).reminder_due_at))
        for cid, due in timers:
            self.outreach.schedule((self.account, cid), due)
        # Only remember committed changes. A failed page can be retried.
        self.known.update((report.ndr_id, report) for report in batch)
        return len(batch)


def configured_api_key() -> str:
    local = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    key = os.getenv("TMS_API_KEY") or local.get("TMS_API_KEY")
    if not key or not key.strip():
        raise SystemExit("Missing TMS_API_KEY.")
    return key.strip()


def poll_forever(stop: Event, *, google_dns: bool = False, outreach=None) -> None:
    """One worker per web process. No database connection stays open between scans."""
    try:
        start_at = None
        if os.getenv("AUTO_OPEN_FROM"):
            try:
                start_at = datetime.fromisoformat(os.environ["AUTO_OPEN_FROM"])
                if start_at.tzinfo is None:
                    raise ValueError
            except ValueError:
                logger.error("Automatic openings disabled. AUTO_OPEN_FROM needs a date, time and time zone.")
                start_at = None
        poller = NDRPoller(configured_api_key(), google_dns=google_dns,
                           outreach=outreach, start_at=start_at)
    except SystemExit:
        logger.error("Polling disabled. Missing TMS_API_KEY.")
        return
    while not stop.is_set():
        started = monotonic()
        try:
            scanned, changed = poller.scan(stop=stop)
            if stop.is_set():
                return
            logger.info("NDR scan complete. Scanned %d, changed %d.", scanned, changed)
            delay = POLL_SECONDS - (monotonic() - started)
        except (TMSError, psycopg.Error, SystemExit, ValueError, KeyError, TypeError) as error:
            # Provider errors may contain identifiers or the full rejected row.
            logger.warning("NDR scan failed (%s). Retrying in 60 seconds.", type(error).__name__)
            delay = 60
        stop.wait(max(1, delay))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--google-dns", action="store_true", help="Resolve Neon using Google DNS.")
    parser.add_argument("--pages", type=int, help="Limit this one-time import to the first N pages.")
    args = parser.parse_args()
    if args.pages is not None and args.pages < 1:
        parser.error("--pages must be positive")
    key = configured_api_key()
    try:
        poller = NDRPoller(key, google_dns=args.google_dns)
        scanned, changed = poller.scan(max_pages=args.pages)
    except (TMSError, psycopg.Error, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"NDR scan failed ({type(error).__name__}). Safe to retry.") from None
    print(f"OK: Scanned {scanned} open reports. New or changed: {changed}.")


if __name__ == "__main__":
    main()
