"""Read the sample report, shipment and first two open pages without exposing PII."""

from itertools import islice
from pathlib import Path

from dotenv import dotenv_values

from tms_client import TMSClient, TMSError


def main() -> None:
    try:
        settings = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
        key = (settings.get("TMS_API_KEY") or "").strip()
        awb = (settings.get("TMS_TEST_AWB") or "").strip()
        if not key or not awb:
            raise ValueError
    except (OSError, KeyError, ValueError):
        raise SystemExit("Check TMS_API_KEY and TMS_TEST_AWB in .env.") from None

    try:
        with TMSClient(key) as client:
            found = any(
                report.get("reason_code") == "CUSTOMER_NOT_REACHABLE"
                for page in client.ndr_pages(awb=awb)
                for report in page
            )
            if not found:
                raise SystemExit("Expected test NDR missing from open reports.")
            client.shipment(awb)
            print("OK: Test NDR and shipment timeline found.")
            pages = list(islice(client.ndr_pages(), 2))
            count = sum(len(page) for page in pages)
            print(f"Read {len(pages)} open NDR pages with {count} distinct reports.")
            available = client.serviceable("560038")
            print(f"Sample pincode serviceable: {available}")
    except TMSError as error:
        raise SystemExit(str(error)) from None
    except ValueError:
        raise SystemExit("Invalid sandbox settings.") from None


if __name__ == "__main__":
    main()
