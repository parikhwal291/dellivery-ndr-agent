"""Manually verify the Postgres connection without changing any data."""

import argparse

import psycopg

from database import connect_database


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--google-dns", action="store_true",
        help="Use Google DNS for the Neon hostname if local DNS fails.",
    )
    args = parser.parse_args()
    try:
        with connect_database(google_dns=args.google_dns) as connection:
            result = connection.execute("SELECT 1").fetchone()
    except psycopg.Error:
        raise SystemExit("Database query failed.") from None

    if result != (1,):
        raise SystemExit("Unexpected database response.")
    print("OK: Postgres returned 1. Connection closed.")


if __name__ == "__main__":
    main()
