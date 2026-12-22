"""Read back the existing sandbox test NDR without printing customer data."""

from pathlib import Path

import httpx


def main() -> None:
    try:
        lines = Path(__file__).with_name(".env").read_text(encoding="utf-8-sig").splitlines()
        settings = dict(line.split("=", 1) for line in lines if "=" in line)
        key = settings["TMS_API_KEY"].strip()
        awb = settings["TMS_TEST_AWB"].strip()
        if not key or not awb:
            raise ValueError
    except (OSError, KeyError, ValueError):
        raise SystemExit("Check TMS_API_KEY and TMS_TEST_AWB in .env.") from None

    try:
        response = httpx.get(
            "https://d2fx6o52qv8n2b.cloudfront.net/v1/ndr",
            params={"awb": awb},
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
        response.raise_for_status()
        reports = response.json()["data"]
    except httpx.HTTPStatusError as error:
        raise SystemExit(f"Sandbox returned HTTP {error.response.status_code}.") from None
    except (httpx.RequestError, ValueError, KeyError, TypeError):
        raise SystemExit("Sandbox lookup failed. Check connectivity and response format.") from None

    if not any(
        report.get("awb") == awb and report.get("reason_code") == "CUSTOMER_NOT_REACHABLE"
        for report in reports
    ):
        raise SystemExit("The test NDR did not match the expected shipment and reason.")

    print("OK: Test NDR found. Shipment number and failure reason match.")


if __name__ == "__main__":
    main()
