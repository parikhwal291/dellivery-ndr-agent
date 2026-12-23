# Deploy the health check on Render Free

Today's goal is a public URL ending in `/health` that returns `{"status":"ok"}`. This checks that the web process answers requests. The chat, database and sandbox integration are separate milestones.

## 1. Connect GitHub

1. Open the [Render dashboard](https://dashboard.render.com/) and use a free Hobby workspace. Choose **New → Web Service**. A web service runs Python on a server.
2. Connect GitHub and select [parikhwal291/dellivery-ndr-agent](https://github.com/parikhwal291/dellivery-ndr-agent). If prompted, grant access only to this repository.
3. Follow the [Render web service setup](https://render.com/docs/web-services) with these settings.

| Field | Value |
|---|---|
| Name | `dellivery-ndr-agent` or an available variation |
| Language / runtime | Python 3 |
| Branch | `main` |
| Root directory | Leave blank. Both `main.py` and `requirements.txt` are at the top level. |
| Instance type | **Free** at $0 |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Environment variable | `PYTHON_VERSION` with value `3.13.12` to match the local Python version |
| Health check path | `/health` under Advanced |

The build command installs the packages on Render. The start command runs Uvicorn, the server that loads the `app` object from `main.py`. Paste the command into Render exactly as shown. Render supplies `$PORT`, the network port it uses to reach the app. See [Render's FastAPI guide](https://render.com/docs/deploy-fastapi) and [Python version settings](https://render.com/docs/python-version).

Leave all API keys, the local `.env` file and customer data off Render for this step. The route needs none of them. Skip paid disks, databases and upgrades. If the form shows a charge, stop and check the instance type.

## 2. Deploy and verify

Select **Deploy Web Service** and follow the build logs. When the service is **Live**, copy its actual public HTTPS address from the dashboard. In PowerShell, run the following and paste that address when prompted, without `/health`.

```powershell
$baseUrl = Read-Host "Paste the Render service URL"
$healthUrl = $baseUrl.TrimEnd('/') + '/health'
$response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl
$response.StatusCode
$response.Content
```

Expected output

```text
200
{"status":"ok"}
```

Open the same URL ending in `/health` in a browser too. A 404 at the bare homepage is expected while the app has no homepage. If the service fails to start, check the first error in the logs, the blank root directory and the exact start command. If Render reports a failed [health check](https://render.com/docs/health-checks), verify the path is `/health`.

## 3. Monitor the public URL

In [UptimeRobot Free](https://uptimerobot.com/pricing/), create one **Keyword** monitor. Use the full HTTPS address ending in `/health`, check every five minutes and alert when the keyword `"status":"ok"` is missing. This checks the reply body and can catch a loading page. Confirm the monitor reports **Up** after a check. Never include a key in this URL.

[Render Free](https://render.com/docs/free) can sleep after 15 minutes without inbound traffic. Waking can take about a minute. An external monitor cannot guarantee availability. One continuously running service uses 744 of the workspace's 750 free hours in January. Check the workspace usage regularly. Health checks must stay independent of Neon, the TMS and Gemini.

## 4. Enable automatic NDR imports after database setup

The app starts with polling off. First install the six tables in the Neon `ndr` schema once. To check the first two pages locally, use this PowerShell command from the project folder. The Google DNS option is for the local Windows lookup issue.

```powershell
.\.venv\Scripts\python.exe poll_ndrs.py --google-dns --pages 2
```

Run it again with the same reports. Expect `New or changed: 0`. Each command starts a new process and reads the saved records once. The long-running worker remembers them between scans.

To run automatic imports on Render, set `TMS_API_KEY` and `DATABASE_URL` privately in the service's environment settings. Set `POLLING_ENABLED` to `1` and run one web process. Use the default DNS settings on Render. Keep the local script stopped while the hosted worker is active so both processes do not compete for the same TMS allowance.

The worker scans all open pages at startup and every 20 minutes. The initial import can take several minutes. Look for `NDR scan complete` and the scanned and changed counts in service logs. Failed scans retry after a minute. Set `POLLING_ENABLED` to `0` and restart to pause imports. The worker only reads the TMS and saves cases in Neon. Customer outreach and shipment changes are separate steps.

## 5. STOP and the evaluation routes

Use one web process. When `POLLING_ENABLED=1`, a separate worker also checks for pending opt-outs on startup using the configured sandbox key. It can write those opt-outs to the TMS. Between jobs it waits in memory. Health requests never check the queue or open a database connection.

Set `EVAL_ENABLED=1` to expose the two judge routes in the plan. Leave it off for ordinary development. The routes can opt out a contact, book a reattempt, update an address, switch payment mode or confirm a return in the sandbox. Use fictional sandbox identities.

The start request looks up the supplied tracking number with the supplied key and chooses the latest open attempt. Repeating it for the same report returns the saved conversation ID without creating another greeting. Separate sandbox keys keep separate histories even for the same tracking number. A disabled route returns HTTP 404. A missing session after restart also returns 404, so reconnect through the start route.

The message request waits for the app to finish its decision and any bounded write verification. A normal response contains a `messages` list. An empty list means the bot has nothing to send, including after STOP or human takeover. Both routes use the same conversation logic in `orchestrator.py`. No model key is needed.

To check the judge interface locally with simulated TMS responses, run this from the repository root in PowerShell. The database tests need a configured Neon connection and create temporary fictional records. Enable the optional DNS workaround only on machines that need it.

```powershell
$env:RUN_NEON_TESTS="1"
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -p test_eval_contract.py -v
```

For payment and return requests the customer must first choose an action, then confirm that specific change. A payment claim goes to desk review. The TMS handles the payment link. A prepaid setting tells us which payment method is selected. It does not establish that money was received.

The simulated TMS tests use the shipment field `payment_mode` with values `cod` and `prepaid`, and the shipment status `RTO` for a confirmed return. The app also recognises `RTO_INITIATED` and `RTO_CONFIRMED`. Verify these fields against the hosted sandbox before judging. If the app cannot verify the result, it keeps the change pending.

For an address correction, the agent keeps known shipment details, asks for missing fields, checks six digits locally and queries the TMS for serviceability. The customer sees the proposed address in the private response. Chat history retains placeholders. The structured draft and saved write contain the actual fields needed for delivery. The agent confirms success only when the shipment address matches all four fields. An address change does not schedule another delivery.

For a reattempt, the agent reads back the date and slot before saving a confirmed action. It checks the shipment and timeline before reporting success. If verification fails, the customer sees a pending message. Reconnect with the same key and tracking number to check a pending result even when the report has closed. Further customer messages during verification cannot trigger a new booking.

The judge key lives only in server memory. After a restart, repeat the start request with the same key to reconnect and reload pending work. The database block remains active throughout. A missing key cannot be replaced with the demo key.

The local block, one acknowledgement and a pending action commit together. The request waits for up to three attempts with the same action key and checks the shipment after a lost response. A rate limit can extend the wait. Failed batches retry after 1, 2, 4, 8 minutes and so on, up to an hour between batches. No retry sends a chat message. If the connection drops after the acknowledgement is saved, inspect the history. Replaying STOP returns no second acknowledgement.

## 6. Reminders and desk handoff

When either polling or evaluation is enabled, the same web process starts a timer for silent conversations. At startup it reads saved deadlines once. It waits in memory until the next job is due. The timer uses no TMS credentials. The health route remains independent of Neon.

Pilot timing is measured from the opening message. At 30 minutes the worker saves one reminder in the web chat history. At 60 minutes it marks an unanswered case for human review and pauses the bot. A restart after both times skips the late reminder. Render sleep can delay processing until the app wakes. A reply cancels both silence deadlines. STOP cancels contact across shipments for that customer in the same account.

An explicit request for a person goes to the desk. Two consecutive general clarification attempts also trigger handoff. Address details and numeric date answers use their own validation. The handoff state queues a case for review. A desk operator still needs to take ownership. The public chat and desk screens are separate milestones. Neither the timer nor handoff sends a real WhatsApp message.
