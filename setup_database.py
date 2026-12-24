"""Check the initial NDR schema in a rolled-back transaction. Use --apply to install."""

import argparse
from pathlib import Path

import psycopg

from database import connect_database


def verify_schema(db: psycopg.Connection) -> None:
    """Exercise real Postgres constraints using synthetic cases."""
    db.execute("""
        INSERT INTO shipments (account_ref, awb, customer_ref, brand)
        VALUES ('demo', 'parcel', 'customer', 'Test'), ('other', 'parcel', 'customer', 'Test')
    """)
    case_sql = """
        INSERT INTO conversations (account_ref, awb, ndr_id, reason_code, attempt_no, attempted_at)
        VALUES (%s, 'parcel', %s, 'CUSTOMER_NOT_REACHABLE', %s, now())
        ON CONFLICT (account_ref, ndr_id) DO NOTHING RETURNING id
    """
    first = db.execute(case_sql, ('demo', 'report-1', 1)).fetchone()[0]
    if db.execute(case_sql, ('demo', 'report-1', 1)).fetchone():
        raise SystemExit("Repeated NDR created another conversation.")
    second = db.execute(case_sql, ('demo', 'report-2', 2)).fetchone()[0]
    db.execute(case_sql, ('other', 'report-1', 1))

    action_sql = """
        INSERT INTO actions (conversation_id, account_ref, awb, proposal_version, kind, request_body)
        VALUES (%s, 'demo', 'parcel', %s, %s, '{}')
        ON CONFLICT DO NOTHING RETURNING idempotency_key
    """
    key = db.execute(action_sql, (first, 1, 'reattempt')).fetchone()[0]
    db.execute("UPDATE actions SET status = 'unverified' WHERE idempotency_key = %s", (key,))
    if db.execute(action_sql, (second, 1, 'reattempt')).fetchone():
        raise SystemExit("An unverified action allowed a competing booking.")
    # Test STOP in isolation, then return to the booking scenario.
    with db.transaction(force_rollback=True):
        if not db.execute(action_sql, (first, 2, 'opt-out')).fetchone():
            raise SystemExit("An unverified booking blocked STOP.")
    db.execute("UPDATE actions SET status = 'succeeded' WHERE idempotency_key = %s", (key,))
    if db.execute(action_sql, (first, 1, 'reattempt')).fetchone():
        raise SystemExit("A repeated confirmation created another action.")
    if not db.execute(action_sql, (second, 1, 'reattempt')).fetchone():
        raise SystemExit("A settled booking blocked a new proposal.")

    reminder_sql = """
        INSERT INTO messages (conversation_id, sender, kind, masked_text)
        VALUES (%s, 'agent', 'reminder', 'Test reminder') ON CONFLICT DO NOTHING
    """
    db.execute(reminder_sql, (first,))
    if db.execute(reminder_sql, (first,)).rowcount:
        raise SystemExit("A second reminder was accepted.")
    block_sql = """
        INSERT INTO opt_outs (account_ref, customer_ref)
        VALUES ('demo', 'customer') ON CONFLICT DO NOTHING
    """
    db.execute(block_sql)
    if db.execute(block_sql).rowcount:
        raise SystemExit("A repeated STOP created a second contact block.")


def upgrade_private_transcripts(db: psycopg.Connection) -> None:
    """Add optional storage for originals while preserving existing message history."""
    with db.transaction():
        db.execute("SET LOCAL lock_timeout = '5s'")
        db.execute("""
            ALTER TABLE ndr.messages ADD COLUMN IF NOT EXISTS raw_text text
            CONSTRAINT messages_raw_text_customer_only CHECK (raw_text IS NULL OR sender = 'customer')
        """)
        db.execute("""
            ALTER TABLE ndr.messages ADD COLUMN IF NOT EXISTS operator_text text
            CHECK (operator_text IS NULL OR sender = 'operator')
        """)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--google-dns", action="store_true", help="Resolve Neon using Google DNS.")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--apply", action="store_true", help="Create the ndr schema in Postgres.")
    operation.add_argument("--upgrade-private-transcripts", action="store_true",
                           help="Add private transcript storage to an existing database.")
    args = parser.parse_args()
    schema = (Path(__file__).parent / "db" / "schema.sql").read_text(encoding="utf-8")

    try:
        with connect_database(google_dns=args.google_dns) as db:
            if args.upgrade_private_transcripts:
                upgrade_private_transcripts(db)
                print("OK: Private transcript storage is ready.")
                return
            # The preview and all its sample rows disappear together, even on success.
            with db.transaction(force_rollback=True):
                db.execute("CREATE SCHEMA ndr_preview")
                db.execute("SET LOCAL search_path TO ndr_preview")
                db.execute(schema)
                verify_schema(db)
            print("OK: Schema checks passed. Preview rolled back.")

            if args.apply:
                with db.transaction():
                    db.execute("CREATE SCHEMA ndr")
                    db.execute("SET LOCAL search_path TO ndr")
                    db.execute(schema)
                print("OK: Created six tables in the ndr schema.")
    except psycopg.errors.DuplicateSchema:
        raise SystemExit("Target schema already exists. Existing tables were preserved.") from None
    except psycopg.Error as error:
        raise SystemExit(f"Database setup failed ({error.sqlstate or 'connection error'}).") from None


if __name__ == "__main__":
    main()
