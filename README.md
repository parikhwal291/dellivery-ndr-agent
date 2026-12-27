# Dellivery NDR Rescue

Dellivery’s operations desk follows up on failed deliveries by phone. This pilot gives customers a web chat to correct an address, choose a new delivery slot, switch from cash on delivery to prepaid, or decline a parcel. It supports English, Hindi, Hinglish and Tamil. The desk can see the conversation, check what happened and take over.

India AI Open · FDE Build round · Solo project

[Live demo](https://dellivery-ndr-agent-xta7.onrender.com/) · [Delivery desk](https://dellivery-ndr-agent-xta7.onrender.com/ops) · [Health check](https://dellivery-ndr-agent-xta7.onrender.com/health)

## Try it in two minutes

1. Open the **Live demo** and choose **Delivery on another day**. Select your language.
2. Pick an offered day and **Evening**. Check that the assistant repeats the proposed day and slot before any simulated change.
3. Confirm with the positive quick reply. In Hinglish, you can also type `chalega, kar dijiye`. The status changes to **Update verified**.
4. Start a **New demo** in the same scenario and pick another offered day. When asked for a time slot, type `STOP`. The app acknowledges once and closes the composer.

Use fictional details. The public demo simulates the transport system. The first page load can take about a minute if the free web service has gone idle.

**Try the operations desk without a password.** Open [Delivery desk](https://dellivery-ndr-agent-xta7.onrender.com/ops) and click **Try Demo Desk**. Filter by **Address issue**, open **DEMO-002**, choose **Take over** and send a fictional reply. Inspect the conversation and timeline. Choose **Simulate customer STOP** and check that replies are blocked. These cases are independent of the customer demo. Use the dashboard’s **Refresh** button to keep working. Reloading the page starts over.

To compare brand policies, choose **Cash payment unavailable**. The **Friendly brand** uses a casual greeting, supports all four languages and offers prepaid. The **Formal brand** uses a formal greeting, offers English and Hindi, and keeps cash on delivery. Try typing `pay online` with the Formal brand selected. The app asks you to reschedule instead, and STOP still works in all four languages.

## Test logins

| Entry point | How to access it |
| --- | --- |
| [Customer demo](https://dellivery-ndr-agent-xta7.onrender.com/) | Open in a private window. No account or key is required. Each demo uses an isolated fictional shipment. |
| [Try Demo Desk](https://dellivery-ndr-agent-xta7.onrender.com/ops) | No password. Each visit gets separate fictional cases for up to 30 minutes. All actions are simulated. |
| Hosted staff desk | Private password only. The project owner can demonstrate the connected account during the walkthrough. |
| [Local desk](http://127.0.0.1:8000/ops) | Use the password you set as `DESK_PASSWORD` in the setup below. There is no username. Import fictional reports with your own sandbox key to populate the list. |
| Judge API | The start request accepts the judge's sandbox key. A desk session is unnecessary. |

## Feature status

| Requirement | Status and evidence |
| --- | --- |
| M1 · Discovery | [Pilot workflow, scope, targets and risks](docs/discovery.md) |
| M2–M4 · Delivery workflow | Implemented. Polling, four-language chat, confirmed writes, recovery and shipment history. [Architecture and data model](ARCHITECTURE.md) |
| M5–M6 · Desk and safety | Implemented. Filters, metrics, takeover, masked model inputs, financial wording checks and persistent STOP. [Checks and limitations](docs/evaluation.md) |
| G1 · Evaluation | Replay and cost per provisional rescue available. Confirmed delivery costs require rollout data. |
| G2 · Brand settings | Two fictional profiles demonstrate tone, language and prepaid policy. |
| Bonus | Sandbox pincode checks and native Hindi and Tamil replies implemented. Outbound voice calls are outside the pilot. |

## How it works

A non-delivery report (NDR) records a failed delivery attempt. The transport management system (TMS) stores shipments, delivery changes and their history.

```mermaid
flowchart LR
    A[TMS sandbox] -->|Read open reports| B[FastAPI conversation service]
    C[Customer web chat] <-->|Replies and confirmations| B
    B -->|Apply and verify confirmed changes| A
    B <-->|Save and load state| D[(Neon Postgres)]
    E[Signed-in operations desk] <-->|Review and take over| B
    B <-->|Approved timing hints only| F[Optional Gemini adapter]
```

- **Five opening flows.** The first question depends on why the delivery failed. The app handles unreachable customers, address issues, requests for a later delivery, refusals, and cash unavailability. Address changes check pincode serviceability. Reattempts must be between today and three days ahead in India Standard Time, with Sundays excluded.
- **Confirmation before a write.** The app stores the proposed change and waits for a clear yes. It saves an idempotency key, a unique identifier it reuses on retries so the TMS can recognize the same write. If the TMS loses its reply, the app checks the shipment and its timeline. Until the change is verified, the customer sees that it is still being confirmed.
- **Desk and reminders.** The app polls open reports and can start chats for newly discovered eligible reports after a configured start time. The desk shares the private link. After 30 minutes of silence, the app saves one reminder in the chat. After 60 minutes it hands the case to the desk. The desk can filter cases, inspect the timeline, take over and reply.
- **Privacy and STOP.** STOP saves a local contact block first, acknowledges once and sends the opt-out to the TMS. The block survives restart and prevents further bot messages, reminders and desk replies while any TMS retry is pending. The app masks shared history and keeps original customer replies in the signed-in desk view. Typed desk replies are also delivered to the intended private chat. Recognized refund, discount and free-delivery promises are blocked.
- **Model and hosting.** Local rules handle clear replies. Optional Gemini 3.5 Flash-Lite receives only reviewed timing signals and proposed dates. The app checks the result and gets confirmation separately. Address text and unclear personal details stay local. On provider failure the app asks a focused question or hands off. FastAPI and plain HTML, CSS and JavaScript run on Render Free, with Neon Free Postgres for state. `/health` checks the web process without waking Neon or calling Gemini or the TMS.

## Run locally

Use Python 3.13 and PowerShell from the repository root. The copy command preserves any existing local settings. [Environment template](.env.example)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

The homepage preview and `/health` run without secrets. To send messages in the demo, set `DATABASE_URL` to your own Neon connection string in the local, ignored `.env` file. For a fresh database, create the tables once.

```powershell
.\.venv\Scripts\python.exe setup_database.py --apply
```

For the local desk, set `TMS_API_KEY` in `.env` to your own [TMS sandbox](https://d2fx6o52qv8n2b.cloudfront.net/) key. Set `DESK_PASSWORD` to a unique local password of at least 24 characters. With your own fresh database, run `.\.venv\Scripts\python.exe poll_ndrs.py --pages 1` once to import one page of reports. Demo chats use separate accounts and stay out of this list.

Start the local app with the environment file so the desk password and feature flags load too. Open [the local demo](http://127.0.0.1:8000/) or check [health](http://127.0.0.1:8000/health) for `{"status":"ok"}`.

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --env-file .env --host 127.0.0.1 --port 8000
```

| Setting | When to use it |
| --- | --- |
| `DATABASE_URL` | Sending demo messages, using the desk, or running the judge routes |
| `TMS_API_KEY` | Importing sandbox reports and using the desk or private chat links |
| `DESK_PASSWORD` | Desk login. Use a unique password of at least 24 characters. |
| `EVAL_ENABLED=1` | Enable judge routes. The start request supplies its own sandbox key. |
| `POLLING_ENABLED=1`, `AUTO_OPEN_FROM` | Import reports and start eligible new chats from a fixed timestamp with a time zone |
| `GEMINI_ENABLED=1`, `GEMINI_API_KEY` | Optional model assistance with an explicitly verified free-tier project |

See the [deployment guide](docs/deployment.md) for Render setup, existing database upgrades, monitoring, and the complete configuration. Keep the `.env` file, pilot pack and private chat links out of the public repo.

## Judge routes

The hosted judge routes are enabled. For local evaluation set `EVAL_ENABLED=1` in `.env` and restart the server. Use your sandbox key and a fictional parcel. Confirmed actions write to the supplied sandbox tenant.

| Request | JSON body | JSON response |
| --- | --- | --- |
| `POST /api/eval/conversations` | `{"awb":"<sandbox tracking number>","tms_api_key":"<sandbox key>"}` | `{"conversation_id":"<id>","messages":[{"text":"<reply>"}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text":"<customer message>"}` | `{"messages":[{"text":"<reply>"}]}` |

The second route returns after the action and its bounded verification attempts. `{"messages":[]}` means the assistant has nothing to send, including after a repeated confirmation on a resolved booking. After an app restart, call the start route again with the same parcel and key.

## Evidence and tests

| Check | Result |
| --- | --- |
| Supplied conversations | 300/300 expected outcomes across the four languages using a fake TMS, with Gemini disabled |
| Lost successful responses | All 224 simulated writes verified by reading back the result |
| Replay cost | ₹0.00 in additional charges across 300 chats ÷ 183 verified delivery changes = ₹0.00 per provisional rescue. [Cost assumptions](docs/evaluation.md#cost-per-rescue) |
| Day 5 fresh messages | 16/20 before fixes and 20/20 after, including STOP, confirmation and date corrections |
| Hosted sandbox booking | Both judge routes returned HTTP 200. One repeat `yes` left the TMS booking count at one. |

Run the offline Python and JavaScript checks from the repository root. Database-dependent Python tests are skipped by default. The JavaScript tests use Node.js.

```powershell
$env:RUN_NEON_TESTS = '0'
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -q
node --test tests/test_ops_visibility.js tests/test_ui_usability.js
```

To regenerate the report, place the supplied pilot ZIP in `data/`, configure Neon and run `.\.venv\Scripts\python.exe -B -X utf8 replay.py --replay-cost-inr 0.00`. The amount is total additional spend across the whole replay. Add `--google-dns` if needed for local Neon name resolution. See the [discovery note](docs/discovery.md), [evaluation report](docs/evaluation.md), [replay results and command](docs/eval_report.md), and [Render checklist](docs/render-checklist.md).

## AI usage log

Claude helped with planning, prompt writing and code review. I ran the hosted checks myself.

| Stage | AI assistance | How the work was checked |
| --- | --- | --- |
| Discovery and design | Codex helped analyse the brief, group failure reasons and plan the pilot. | Compared the workflow against the official requirements and counted the 2,000 supplied reports. |
| Build and testing | Codex assisted with Python, SQL, browser code, invented test messages and documentation. | Ran tests for wrong dates, repeat confirmations, STOP, lost responses, desk takeover and blocked financial promises. Replayed all 300 examples and checked one hosted booking directly in the sandbox. |
| Runtime model | Gemini 3.5 Flash-Lite can interpret approved timing signals. Local code validates suggestions and asks the customer to confirm. | Checked a fictional live timing request, tested the privacy gate with 96 private examples and ran the sample replay with Gemini disabled. [Evaluation details](docs/evaluation.md) |

## Pilot limits

- The desk shares links manually. Reminders appear in the web chat. The pilot has no WhatsApp delivery or outbound calls.
- The desk reports **provisional rescues**, meaning confirmed delivery changes on contacted shipments whose latest verified action is a delivery change. Actual reattempt success, return rate and cost per completed rescue need delivery and spending data from a rollout.
- Prepaid changes update the TMS payment mode. The app does not collect payment. The desk uses a shared login. Brand policies are configured in [brand_policy.py](brand_policy.py), with two fictional profiles and existing defaults for other brands.
- Free service sleep and quotas can delay processing. The desk pauses scheduled refresh when its tab is hidden. Keep usage within the free tiers and use fictional data in the demo. See the [plan’s free-tier limits](docs/plan.md#free-tier-limits-and-risks).
