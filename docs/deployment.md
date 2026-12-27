# Deploy Dellivery on Render Free

For an existing service, follow the [Render release and sandbox booking checklist](render-checklist.md).

Start with a public URL ending in `/health` that returns `{"status":"ok"}`. This checks that the web process answers requests. For an existing deployment, see [customer chat](#7-customer-chat) below.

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

Open the same URL ending in `/health` in a browser too. The bare homepage should show the chat after the Day 2 changes are deployed. If the service fails to start, check the first error in the logs, the blank root directory and the exact start command. If Render reports a failed [health check](https://render.com/docs/health-checks), verify the path is `/health`.

## 3. Monitor the public URL

In [UptimeRobot Free](https://uptimerobot.com/pricing/), create one **Keyword** monitor. Use the full HTTPS address ending in `/health`, check every five minutes and alert when the keyword `"status":"ok"` is missing. This checks the reply body and can catch a loading page. Confirm the monitor reports **Up** after a check. Never include a key in this URL.

[Render Free](https://render.com/docs/free) can sleep after 15 minutes without inbound traffic. Waking can take about a minute. An external monitor cannot guarantee availability. One continuously running service uses 744 of the workspace's 750 free hours in January. Check the workspace usage regularly. Health checks must stay independent of Neon, the TMS and Gemini.

## Upgrade an existing database for private transcripts

Before deploying the transcript code to Render, run this from the project folder with the same Neon database in local `.env`.

```powershell
.\.venv\Scripts\python.exe setup_database.py --google-dns --upgrade-private-transcripts
```

Expect `OK: Private transcript storage is ready.` The migration makes both the customer original and typed operator reply columns available. Existing message history stays intact. Older customer messages have no original text to recover. Running the command again is safe. A fresh setup already includes both columns.

Accepted customer replies from private chats and judge sessions keep their original text in Neon. Only the signed-in desk can read those originals for its configured account. The public demo stores masked history. Customers can review their active address proposal and read replies from the desk in their private chat. Use fictional data for the hackathon.

## 4. Enable automatic NDR imports after database setup

The app starts with polling off. First install the six tables in the Neon `ndr` schema once. To check the first two pages locally, use this PowerShell command from the project folder. The Google DNS option is for the local Windows lookup issue.

```powershell
.\.venv\Scripts\python.exe poll_ndrs.py --google-dns --pages 2
```

Run it again with the same reports. Expect `New or changed: 0`. Each command starts a new process and reads the saved records once. The long-running worker remembers them between scans.

To run automatic imports on Render, set `TMS_API_KEY` and `DATABASE_URL` privately in the service's environment settings. Set `POLLING_ENABLED` to `1` and run one web process. Use the default DNS settings on Render. Keep the local script stopped while the hosted worker is active so both processes do not compete for the same TMS allowance.

The worker scans all open pages at startup and every 20 minutes. The initial import can take several minutes. Look for `NDR scan complete` and the scanned and changed counts in service logs. Failed scans retry after a minute. Set `POLLING_ENABLED` to `0` and restart to pause imports. The importer only reads the TMS.

### Start chats for new reports

When ready to start the pilot, run `[DateTimeOffset]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")` in PowerShell. Set Render's `AUTO_OPEN_FROM` to that output and keep `POLLING_ENABLED=1`. Save and deploy. Keep this timestamp unchanged on restarts. Without a valid timestamp including a time zone the worker only imports reports.

Only newly discovered reports whose TMS attempt time falls between that timestamp and the scan start for their page qualify. Existing imports, edits to them and older attempts stay out of automatic outreach. A delayed report with an earlier attempt time needs manual review. Avoid running the manual importer alongside Render because it can save reports before the worker sees them.

For eligible cases the worker saves the opening and deadlines together in Neon. It skips blocked or operator-owned cases and hands unknown reasons to the desk. After 30 minutes without a reply it saves one reminder. After 60 minutes it hands off the case. The clock starts when the opening is saved, even if nobody has visited the link yet. These are web chat messages. The desk must share the link separately. Pausing automatic openings does not cancel existing deadlines.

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

An explicit request for a person goes to the desk. Two consecutive general clarification attempts also trigger handoff. Address details and numeric date answers use their own validation. The handoff state queues a case for review. A desk operator still needs to take ownership. Neither the timer nor handoff sends a real WhatsApp message.

## 7. Customer chat

Run one web process. Follow the [local setup](../README.md#run-locally) first. To try the optional Gemini demo, configure your free-tier key in `.env`. Run the following from the repository root in Windows PowerShell. Set `NEON_GOOGLE_DNS=1` only if your local connection needs the DNS workaround.

```powershell
$env:POLLING_ENABLED="0"
$env:EVAL_ENABLED="0"
$env:CHAT_WORKERS="0"
$env:GEMINI_ENABLED="1"
.\.venv\Scripts\python.exe -m uvicorn main:app --env-file .env --host 127.0.0.1 --port 8000
```

Open [the local chat](http://127.0.0.1:8000/). The chat preview uses no database. Sending the first message creates an isolated demo in Neon. Use fictional details only. Demo data uses a separate account per session and remains in the database after the session expires. Exclude demo accounts from real metrics. Demo shipments simulate verification during the request. They have no external courier or payment connection. For a pincode correction, try `12345`, then `111111` (simulated unavailable), then `600001`. Confirm once. Choose **New demo** to start a different fictional parcel.

For Render, deploy the tested branch and check these settings privately. Keep the local Google DNS workaround off on Render.

| Setting | Use |
|---|---|
| `DATABASE_URL` | Existing Neon database with the six tables. Needed to send messages. |
| `TMS_API_KEY` | Configured sandbox tenant for imports and private links. Never send this to the browser. |
| `GEMINI_ENABLED=1`, `GEMINI_API_KEY` | Optional approved timing questions on the verified free project. Remove the flag to run rules only. |
| `EVAL_ENABLED=1` | Enable the two judge endpoints. They use the judge's own key. |
| `POLLING_ENABLED=1` | Enable imports, reminder recovery and pending STOP recovery for the configured tenant. |
| `AUTO_OPEN_FROM` | Fixed pilot start time including time zone. Enables automatic web chat openings during polling. |
| `CHAT_WORKERS=1` | Only needed to run reminder and STOP recovery without polling. Recovery can send a previously saved opt-out to the sandbox. Run one worker process per database. |

The customer page reads history on open, on manual refresh, on returning to an active tab and when a known reminder or handoff is due. It does not poll the database continuously. The tab keeps a temporary session token. Raw message bubbles are kept in page memory only. After reload, sensitive details are hidden except for the active address proposal that needs review.

### Private sandbox chats

For a shipment already imported by the poller, open a second PowerShell window in the repository. Run `.\.venv\Scripts\python.exe open_chat.py --google-dns` and enter the sandbox tracking number at the hidden prompt. Add `--hosted` only once the new version is live on the configured Render site. Both servers must use the same database and sandbox key. The launcher opens a private browser tab. It does not send the link to anyone.

To copy a hosted link on Windows, run `.\.venv\Scripts\python.exe open_chat.py --google-dns --hosted --copy` from a trusted desk computer. The link goes to the clipboard without being printed. Keep clipboard history and syncing off and clear the clipboard after use.

The link grants access to a single case for 24 hours. Anyone holding it can act for that parcel. Keep it out of screenshots and tickets. The browser removes the fragment after reading it. An automatically started chat reuses its history and deadlines. A manual first open of an untouched report checks the sandbox before starting its timer. Private replies **can change the sandbox**, including on STOP. Use the public demo for practice.

### Verify after deployment

1. Check [health](https://dellivery-ndr-agent-xta7.onrender.com/health) for `{"status":"ok"}` and [the homepage](https://dellivery-ndr-agent-xta7.onrender.com/) for the demo.
2. Choose a language and a scenario. Use the quick replies to select a valid day and slot. Check that the chat asks for confirmation before showing a verified change.
3. Start a new demo. Send `Could you come later?`, then `STOP`. Refresh and check for one acknowledgement and a disabled composer. A local fallback is possible if Gemini is unavailable.
4. Keep `/health` as the uptime monitor. It never starts a demo or contacts Neon, Gemini or the TMS.

### Gemini timing suggestions

The adapter asks Gemini 3.5 Flash-Lite for intent, date and slot in JSON. Clear messages go through the local rules. For an unclear timing request, the privacy filter can reconstruct a signal such as `DAY 26 AT 18:00` from a reviewed phrase. It sends the offered dates as context. It keeps names, tracking numbers, pincodes, house numbers and original messages local. Mixed or unfamiliar wording and address conversations stay local too.

The app checks the proposal against the signal and the IST delivery window. For these approximate clock requests, the pilot uses morning for 06:00–11:00, afternoon for 12:00–16:00 and evening for 17:00–21:00. The customer confirms the resulting broad slot in a separate message. Outside those hours or on an invalid model reply, the app asks a timing question or hands off. These ranges are pilot assumptions and do not represent a promised arrival hour.

Google can use free-tier prompts and responses to improve its products, and human reviewers may inspect them. Keep private data out even with the request's `store: false` setting. Use fictional details for demos, and keep the provider disabled if the data-handling terms are unsuitable. [Gemini API terms](https://aistudio.google.com/docs/terms#unpaid-services). The response format follows the [official structured output guide](https://aistudio.google.com/docs/structured-output).

## Sign in to the operations desk

Set a long, unique `DESK_PASSWORD` in Render's **Environment** settings and deploy. Use a password manager to generate and store it. The desk requires at least 24 characters and uses the configured `TMS_API_KEY` to show only that sandbox account. The transcript migration above must already be applied. Open `/ops` on the same service.

The pilot uses one shared desk identity. Sign-in lasts four hours or until the app restarts. The browser gets an HTTP-only session cookie, so JavaScript cannot read it. Sign out on shared computers. Repeated failed sign-ins pause login for up to a minute.

Filter cases by status, reason and time window. Each case shows the conversation and the shipment timeline across attempts. The private chat link expires in 24 hours. Send it only to the intended recipient. Takeover cancels reminders and clears unconfirmed proposals. An outstanding TMS write stays visible for review. After takeover, type a delivery reply or choose one of two translated replies. Customers can refresh their chat to read it. STOP blocks all desk replies.

The typed reply goes to the authorized case history and the customer's private chat. Ordinary history and the timeline carry a placeholder or event code. Application logs contain no reply text. The filter rejects recognized refund, discount and free-delivery wording, including some statements that deny those offers. It is a keyword guard in the four supported languages. Use the desk for delivery updates and refer payment questions to the seller.

The metrics count distinct shipments with attempts in the selected window, across all statuses and reasons. Contacted means the app saved an opening or a desk reply. Replied means it saved a customer response. Resolved counts contacted shipments for which the TMS confirmed an action such as a reattempt or return. Provisional rescue uses verified delivery changes and excludes any shipment whose latest verified action was a return. Median resolution time runs from the failed attempt to the verified action for the same resolved shipments. A provisional rescue does not establish delivery.

To check idle behavior, sign in and open your browser's **Network** panel. Filter for `/api/ops/cases`. While the tab is visible the desk refreshes about every 30 seconds. Switch to another tab for at least 65 seconds. No scheduled requests should appear during that time. Returning to the desk should refresh it once. Existing in-flight requests can finish while the tab is hidden. Other work, such as a due reminder or new report, can wake Neon independently.
