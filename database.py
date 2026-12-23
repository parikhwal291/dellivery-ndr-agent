"""Open a Postgres connection only when a caller requests one."""

import os
from contextlib import contextmanager
from ipaddress import IPv4Address
from pathlib import Path

import certifi
import httpx
import psycopg
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict


def resolve_neon_host(url: str) -> str:
    """Send only the Neon hostname to Google's DNS service."""
    host = conninfo_to_dict(url).get("host", "")
    if not host.endswith(".neon.tech") or "," in host:
        raise SystemExit("--google-dns requires a single Neon hostname.")

    try:
        response = httpx.get(
            "https://dns.google/resolve",
            params={"name": host, "type": "A"},
            timeout=8,
        )
        response.raise_for_status()
        for record in response.json().get("Answer", []):
            if record["type"] == 1:
                address = IPv4Address(record["data"])
                if address.is_global:
                    return str(address)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise SystemExit("Google DNS lookup failed. Check your network.") from None
    raise SystemExit("Google DNS found no public address for the Neon host.")


@contextmanager
def connect_database(*, google_dns: bool = False):
    local = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    url = os.getenv("DATABASE_URL") or local.get("DATABASE_URL")
    if not url:
        raise SystemExit("Missing DATABASE_URL. Add the Neon connection string to .env.")

    try:
        options = {}
        if google_dns:
            # Keep the original hostname for TLS verification. Only the IP lookup changes.
            options = {
                "hostaddr": resolve_neon_host(url),
                "sslmode": "verify-full",
                "sslrootcert": certifi.where(),
            }
        connection = psycopg.connect(url, connect_timeout=15, autocommit=True, **options)
    except (psycopg.Error, ValueError) as error:
        # Database errors can include private connection details.
        if not google_dns and "getaddrinfo" in str(error).lower():
            raise SystemExit("Local DNS lookup failed. Try check_database.py --google-dns.") from None
        raise SystemExit("Connection failed. Check DATABASE_URL and network access.") from None

    with connection:
        yield connection
