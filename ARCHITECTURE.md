# Dellivery NDR Rescue architecture

A non-delivery report (NDR) describes one failed attempt. A shipment can have several attempts. The transport management system (TMS) is the authority on what changed. Postgres records what the customer requested, what the app tried and what it verified.

```mermaid
flowchart TD
    T[TMS sandbox] -->|Open NDRs| P[Poller]
    P --> A[Conversation service]
    J[Judge API] <-->|Start and reply| A
    A <-->|Questions and confirmations| C[Customer web chat]
    A <-->|Approved timing hints only| G[Optional Gemini]
    A -->|Confirmed change or STOP| W[TMS client]
    W <-->|Write and read back| T
    W -->|Verified or pending| A
    A <-->|Cases, messages, actions and timers| D[(Neon Postgres)]
    D -->|History and metrics| O[Signed-in desk]
    O -->|Takeover or reply| A
```

The diagram shows the private sandbox flow. The public demo uses a simulated TMS and an isolated account per session. The desk sees its configured sandbox account. Judge requests use the supplied key. The browser reaches Postgres only through the web service.

## Public desk demo

[Try Demo Desk](demo_desk.py) reuses the dashboard with a separate set of server routes under `/api/demo-desk/`. Each visit gets a random token held in page memory and five fictional cases held in server memory. Requests omit cookies. The server rejects the demo header on other routes and looks up case IDs only inside the visitor's session. Demo actions never open a database connection, create private links, call the TMS or use Gemini.

Sign-out removes the session. Reloading loses the page token. Sessions expire after 30 minutes or a process restart. To bound memory, the process accepts up to 128 concurrent demos and limits conversation length. Simulated STOP closes the fictional case for that visit. The connected staff flow below keeps opt-outs in Postgres.

## From a failed delivery to a verified change

1. **Find the report.** [The poller](poll_ndrs.py) reads open reports in pages of 50, following `next_page` until it is empty. It normally waits 20 minutes between scans. A repeated report maps to the same case. Automatic outreach requires a newly imported report with an attempt time at or after the fixed `AUTO_OPEN_FROM` start time. Older reports stay available for manual review.
2. **Ask in the customer's language.** [Openings](openings.py) cover unreachable customers, address issues, a later delivery request, refusal and cash unavailable. The desk shares a private chat link valid for 24 hours. [The orchestrator](orchestrator.py) coordinates the next question, proposal or handoff. [Brand settings](brand_policy.py) select tone, languages and prepaid availability.
3. **Validate and confirm.** Local rules interpret the reply. [The privacy gate](privacy.py) allows only reviewed timing information to reach [Gemini](gemini.py). Address messages stay local. The app checks pincode serviceability for an address change. A new slot must be today through three days ahead in India Standard Time, excluding Sundays. The customer reviews the current proposal. A correction replaces it and an unclear reply leaves it open.
4. **Write once and check the result.** The app saves the approved proposal version, request and `Idempotency-Key` before sending. This key identifies one operation across retries. If the TMS saves a booking but loses the response, the app checks the shipment and timeline. It reuses the key on a retry. A second “yes” cannot create a second action for that proposal. After limited verification attempts, an uncertain result stays pending, blocks competing changes and gets a “being confirmed” reply.
5. **Handle silence or takeover.** [Outreach](outreach.py) schedules one in-chat reminder after 30 minutes of silence and desk handoff after 60 minutes. The [desk](ops_routes.py) can take over, clear an unconfirmed proposal and send a checked reply. A write already in progress remains visible for review.

**STOP takes priority.** [Opt-out handling](opt_out.py) saves the contact block and cancels outreach before the network call. It acknowledges once. A failed opt-out is retried after increasing waits. The local block survives restarts and prevents further replies, including desk messages. An earlier write already in flight can still be verified and recorded silently.

## Data model

The [database schema](db/schema.sql) uses `account_ref` to separate sandbox accounts. An `awb` is a shipment tracking number. A case is one conversation for one report.

| Table | What one row means | Important rule |
| --- | --- | --- |
| `shipments` | One parcel with a brand and customer reference | Unique by account and tracking number. |
| `conversations` | One attempt, language, state, operator, draft, proposal version and deadlines | Unique by account and report ID. Several cases can point to one parcel. |
| `messages` | One chat entry with sender, time, masked text and optional private text | At most one opening, reminder and STOP acknowledgement of each kind per case. |
| `actions` | One saved TMS request, key, status, attempt count and retry time | Unique by case and proposal version. Only one unresolved shipment change per parcel. STOP can always proceed. |
| `opt_outs` | One blocked contact and the time the block began | Unique by account and customer, covering that customer's other parcels in the account. |
| `timeline_events` | One timestamped event code linked to a case | The desk combines events across attempts for the same parcel. |

Original customer text for private and judge conversations is restricted to the authorized desk view. The intended customer can see desk replies and review their own active address proposal. Drafts and saved write requests can contain addresses. Protect database access and use fictional pilot data. Timeline codes and application logs exclude message bodies and keys.

## Integration contracts

[Judge routes](eval_routes.py) require `EVAL_ENABLED=1`. The [README](README.md#judge-routes) gives the exact request and reply shapes.

| Method and path | Purpose |
| --- | --- |
| `POST /api/eval/conversations` | Read the report using `awb` and `tms_api_key`. Return `conversation_id` and `messages`. |
| `POST /api/eval/conversations/{id}/messages` | Accept `text`. Return `messages` after the action and bounded verification attempts. |

The [TMS client](tms_client.py) sends the sandbox key in the `Authorization` header. It limits traffic to 30 requests per minute per key, respects `Retry-After` on rate limits and spaces out retries on temporary errors.

| Sandbox method and path | Inputs |
| --- | --- |
| `GET /v1/ndr` | `status`, `page`, `per_page` and optional `awb` |
| `GET /v1/shipments/{awb}` | Tracking number for status and timeline |
| `GET /v1/pincodes/{pincode}` | Pincode for serviceability |
| `POST /v1/shipments/{awb}/reattempt` | `date`, `slot`, `note` |
| `POST /v1/shipments/{awb}/address` | `line1`, `landmark`, `city`, `pincode` |
| `POST /v1/shipments/{awb}/payment-mode` | `mode` set to `prepaid` |
| `POST /v1/shipments/{awb}/rto` | `reason` for return to origin |
| `POST /v1/shipments/{awb}/opt-out` | Empty object `{}` |

## Trade-offs

- **One Render process.** FastAPI serves the pages, API and timers together on the free tier. Memory holds login sessions, judge keys and request budgets. Restarting requires signing in again or reopening a judge session with the same key and parcel. Multiple processes would need shared coordination.
- **Polling and sleeping.** Polling avoids a public webhook receiver but can delay first contact. Free hosting can delay timers too. Deadlines live in Postgres and are recovered on startup. The desk refreshes only while visible. `GET /health` checks the process alone, so a healthy response cannot prove the database or TMS is reachable.
- **Rules before AI.** Narrow model inputs reduce exposure and free-tier usage. Some unfamiliar wording needs a follow-up question or a person. The model has no authority to book a slot.
- **Web chat and shared desk login.** This keeps the pilot within budget. Someone must share the link, reminders appear in the chat and the shared login cannot identify individual operators. A verified change counts as a provisional rescue. Actual delivery requires later carrier evidence.
