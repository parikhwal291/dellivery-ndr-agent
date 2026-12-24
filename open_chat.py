"""Open one private chat for a previously imported sandbox shipment."""
import argparse
from getpass import getpass
from hashlib import sha256
import subprocess
import webbrowser

import psycopg

from customer_chat import private_token
from database import connect_database
from poll_ndrs import configured_api_key


def link(db, key, awb, hosted=False):
    account = sha256(key.encode()).hexdigest()
    row = db.execute("""
        SELECT c.id FROM ndr.conversations c
        JOIN ndr.shipments s USING (account_ref, awb)
        LEFT JOIN ndr.opt_outs o USING (account_ref, customer_ref)
        WHERE c.account_ref=%s AND c.awb=%s AND o.customer_ref IS NULL
        ORDER BY c.attempted_at DESC, c.attempt_no DESC LIMIT 1
    """, (account, awb)).fetchone()
    if not row:
        raise SystemExit("No eligible imported parcel in this account.")
    origin = "https://dellivery-ndr-agent-xta7.onrender.com" if hosted else "http://127.0.0.1:8000"
    return origin + "/#" + private_token(row[0], key)


def copy_link(url):
    """Pass the private URL through standard input, keeping it out of process arguments."""
    try:
        subprocess.run(["clip.exe"], input=url.encode("ascii"), check=True)
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("Could not copy the private link. Try without --copy on this computer.") from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosted", action="store_true")
    parser.add_argument("--copy", action="store_true", help="Copy the link to the Windows clipboard.")
    parser.add_argument("--google-dns", action="store_true")
    args = parser.parse_args()
    secret = configured_api_key()
    tracking = getpass("Imported sandbox tracking number (hidden): ").strip()
    try:
        with connect_database(google_dns=args.google_dns) as connection:
            url = link(connection, secret, tracking, args.hosted)
    except psycopg.Error:
        raise SystemExit("Could not load the case.") from None
    if args.copy:
        copy_link(url)
        print("Private link copied. Clear the clipboard after use.")
        raise SystemExit(0)
    if not webbrowser.open_new_tab(url):
        raise SystemExit("Could not launch the browser.")
    print("Opened a private sandbox chat. Confirmed changes affect the sandbox.")
