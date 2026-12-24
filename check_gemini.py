"""One optional Gemini connectivity check. Never import this from the web app."""
import argparse
import os
from pathlib import Path

from dotenv import dotenv_values
import httpx


MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def check(key, *, free_tier_confirmed=False, transport=None):
    if not key or not key.strip():
        return "Missing GEMINI_API_KEY. Add it to the local .env file."
    if not free_tier_confirmed:
        return "No request sent. Verify Free tier in AI Studio before using --free-tier-confirmed."
    try:
        with httpx.Client(transport=transport, timeout=20, follow_redirects=False) as client:
            response = client.post(
                URL,
                headers={"x-goog-api-key": key.strip(), "Api-Revision": "2026-05-20"},
                json={"model": MODEL, "input": "Reply with only the word OK.", "store": False},
            )
        if response.status_code != 200:
            return {
                400: "Check API key and request format.",
                401: "Authentication failed. Check the API key.",
                403: "Access denied. Check project permissions and verification.",
                404: "Check model availability and API endpoint.",
                429: "Quota or rate limit reached. Check AI Studio before retrying.",
            }.get(response.status_code, "Gemini request failed. No automatic retry.")
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != "completed":
            return "Gemini did not confirm a completed interaction."
    except (httpx.HTTPError, ValueError):
        return "Connection or response error. Check network access and API settings."
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--free-tier-confirmed", action="store_true",
                        help="I verified this key belongs to a free-tier project in AI Studio.")
    args = parser.parse_args()
    local = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    error = check(local.get("GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY"),
                  free_tier_confirmed=args.free_tier_confirmed)
    if error:
        raise SystemExit(error)
    print(f"OK. {MODEL} completed one test request.")
