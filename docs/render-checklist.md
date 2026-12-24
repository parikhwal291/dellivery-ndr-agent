# Render release and sandbox booking checklist

## 1. Upgrade the existing Neon database before pushing

- [ ] In PowerShell, open the repository folder. Check privately that the local `.env` points to the same Neon database and branch as Render's `DATABASE_URL`.
- [ ] Run the upgrade below. It adds the optional original customer and typed operator columns while preserving existing messages. Repeating it is safe.

```powershell
.\.venv\Scripts\python.exe -B setup_database.py --google-dns --upgrade-private-transcripts
```

Expect `OK: Private transcript storage is ready.`. If it fails, resolve the connection or schema error before publishing the app change. If this is a brand-new database, use the initial setup in [the deployment guide](deployment.md) once.

## 2. Check Render settings and deploy

- [ ] In **Environment**, check the settings below. Enter keys privately and keep billing on the free plans. [Render environment settings](https://render.com/docs/configure-environment-variables)

| Variable | Value or purpose |
|---|---|
| `DATABASE_URL` | Existing Neon connection string for the upgraded database |
| `TMS_API_KEY` | Existing sandbox tenant key, also in local `.env` for the booking test |
| `DESK_PASSWORD` | Unique password of at least 24 characters |
| `EVAL_ENABLED` | `1` on the judge deployment |
| `POLLING_ENABLED` | `1` for hosted imports and automatic outreach |
| `AUTO_OPEN_FROM` | Existing fixed start time including a time zone. Preserve it across deploys to keep the backlog out of automatic outreach. |
| `GEMINI_ENABLED`, `GEMINI_API_KEY` | Optional. Enable with `1` and the verified free project key. The booking check below uses the date rules. |
| `NEON_GOOGLE_DNS`, `CHAT_WORKERS` | Leave unset on Render with polling enabled. The DNS workaround is for local Windows. |

- [ ] Keep one Free web process and health check path `/health`. The start command is `uvicorn main:app --host 0.0.0.0 --port $PORT`.
- [ ] Run `git push origin main`. Wait until the latest commit is **Live**, or choose **Manual Deploy → Deploy latest commit** if required by your service settings. Compare the live commit with `git rev-parse --short HEAD`. [Render deployments](https://render.com/docs/deploys)
- [ ] Open [health](https://dellivery-ndr-agent-xta7.onrender.com/health) and expect `{"status":"ok"}`. Open [the desk](https://dellivery-ndr-agent-xta7.onrender.com/ops), sign in and open an existing fictional case. Check that the list and transcript load. For a desk reply walkthrough, take over a different fictional case from the parcel used in the next check.

## 3. Book and verify one synthetic test NDR

Run the block below once, after the latest code is live. It creates one synthetic report in the hosted TMS sandbox, uses Render's two judge endpoints to book the next valid evening in India, and checks the shipment directly in the TMS before and after confirmation. It then sends a repeat “yes” and checks the count again. The tracking number and chosen slot are recorded privately in the ignored `.env.render-booking.json` file.

```powershell
@'
import json
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from tms_client import BASE_URL, IST, TMSClient, TMSError

VERIFY_ONLY = False
render = "https://dellivery-ndr-agent-xta7.onrender.com"
state = Path(".env.render-booking.json")
key = dotenv_values(".env", interpolate=False).get("TMS_API_KEY")
if not key:
    raise SystemExit("Set TMS_API_KEY in .env first.")


def read_booking(tms, expected, count):
    shipment = tms.shipment(expected["awb"])
    events = sum(event.get("event") == "REATTEMPT_SCHEDULED" for event in shipment["timeline"])
    print(f"TMS reattempt count: {events}")
    if events != count:
        raise SystemExit("Unexpected timeline count. Stop and inspect this shipment.")
    if count:
        booked = shipment.get("next_attempt") or {}
        if (booked.get("date"), booked.get("slot")) != (expected["date"], expected["slot"]):
            raise SystemExit("TMS date or slot differs. Stop and inspect this shipment.")
        print(f"TMS verified {expected['date']} {expected['slot']} IST.")


try:
    with TMSClient(key) as tms, httpx.Client(timeout=75, follow_redirects=False) as web:
        if VERIFY_ONLY:
            read_booking(tms, json.loads(state.read_text(encoding="utf-8")), 1)
            raise SystemExit(0)

        route = render + "/api/eval/conversations"
        if web.get(render + "/health").json() != {"status": "ok"} or web.get(route).status_code != 405:
            raise SystemExit("Check the Render build and EVAL_ENABLED before creating a test report.")

        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:
            day += timedelta(days=1)
        nonce = uuid4().hex
        # Exclusive creation prevents an accidental rerun from making a second parcel.
        with state.open("x", encoding="utf-8") as record:
            json.dump({"creation_key": nonce}, record)
        created = web.post(BASE_URL + "sandbox/ndr",
                           headers={"Authorization": "Bearer " + key, "Idempotency-Key": nonce},
                           json={"reason_code": "FUTURE_DELIVERY_REQUESTED",
                                 "language": "en", "customer_name": "Synthetic Render Trial"})
        created.raise_for_status()
        row = created.json()
        awb = row.get("awb") or row.get("ndr", {}).get("awb") or row.get("shipment", {}).get("awb")
        if not awb:
            raise SystemExit("The sandbox did not return a tracking number. Inspect it before retrying.")
        expected = {"awb": awb, "date": day.isoformat(), "slot": "evening"}
        state.write_text(json.dumps(expected), encoding="utf-8")
        read_booking(tms, expected, 0)

        def post_json(url, body):
            response = web.post(url, json=body)
            response.raise_for_status()
            return response.json()

        opened = post_json(route, {"awb": awb, "tms_api_key": key})
        messages = route + "/" + opened["conversation_id"] + "/messages"
        date_text = day.strftime("%d/%m/%Y")
        proposal = post_json(messages, {"text": date_text + " evening"})
        target = {"messages": [{"text": f"Shall we deliver on {date_text} in the evening?"}]}
        if proposal != target:
            raise SystemExit("Render did not propose the expected date and slot. Stopping before confirmation.")
        read_booking(tms, expected, 0)
        reply = post_json(messages, {"text": "yes"})
        read_booking(tms, expected, 1)
        if reply != {"messages": [{"text": f"Delivery is scheduled for {date_text} in the evening."}]}:
            raise SystemExit("TMS verified the booking but Render did not confirm it. Check the timeline.")
        repeated = post_json(messages, {"text": "yes"})
        read_booking(tms, expected, 1)
        if repeated != {"messages": []}:
            raise SystemExit("The repeat produced a reply. Check the conversation.")
        print("PASS: One synthetic booking. Repeat confirmation was silent.")
except FileExistsError:
    raise SystemExit("A test already started. Keep the record and use VERIFY_ONLY = True.")
except (httpx.HTTPError, TMSError, ValueError, KeyError, TypeError, OSError):
    raise SystemExit("Test stopped. Keep the local record and verify directly before attempting another booking.")
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
```

Expected timeline counts are **0, 0, 1, 1**. For a read-only check later, rerun the block with `VERIFY_ONLY = True`. If a request fails or times out, keep the file and use the read-only check. If the file contains only a creation key, inspect the sandbox for the synthetic report before taking any further action. Keep tracking numbers and keys out of public logs and screenshots.
