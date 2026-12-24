# Dellivery NDR Rescue | Solo build plan, 22–27 December 2026

**Budget is ₹0 through 31 January 2027.** Use free plans only, with no paid fallback. The demo should prove that when a booking succeeds but its reply disappears, the customer gets an honest update, the courier sees one booking and the desk can explain what happened.

## 1. Whose problem are we solving?

A non-delivery report (NDR) records a failed delivery attempt. Dellivery's 40-person operations (ops) desk in Gurugram phones customers from a spreadsheet. The client says they reach about 35%, often too late. About 18% of cash-on-delivery (COD) orders fail on attempt one. Sending a parcel back to its origin (RTO) costs the brand ₹150–₹200.

The customer needs an easy way to fix delivery or decline it. The courier needs one accurate instruction in the transport management system (TMS). Fatima's desk needs to see who needs help and take over immediately. Ritu, the ops head, needs evidence that deliveries improve at a reasonable cost. We'll aim to **send a first chat within 30 minutes of failure** and measure replies separately. A web chat alone cannot guarantee anyone sees it.

### What I verified on 22 December

I read the official statement, `AGENTS.md`, the README, client brief and kick-off transcript in the local v1.1 ZIP, and counted both data files inside it. The official statement takes priority. The [live TMS instructions](https://d2fx6o52qv8n2b.cloudfront.net/) match it. An API is a way for programs to exchange requests and replies. I only read public information. No sandbox account, model call or write was tested.

[GitHub](https://github.com/parikhwal291/dellivery-ndr-agent) reports a public repository created 22 December at 15:04:52 India Standard Time (IST). This meets the after-21-December rule in project memory. Check the exact unlock time against the portal. Local `main` has no commits yet. A commit is a saved version of the work.

| What the pack actually contains | Design consequence |
|---|---|
| 2,000 COD events across 10 brands, each with a distinct shipment number (AWB) and NDR ID. 985 first attempts and 1,015 second attempts. | Handle both. Don't infer the first-failure rate or all 2,000 brands' behaviour from failures alone. Track each attempt separately. |
| Language preferences are Hindi 675, English 452, Tamil 260 and missing 613. No explicit Hinglish. The 300 chats include 94 English, 88 Hinglish, 69 Hindi and 49 Tamil. | Offer a language choice and adapt to replies. A missing preference doesn't tell us which language to use. |
| The samples have expected answers (“gold”), no AWB, and only 130 distinct sequences of customer messages, counting silence once. Every multi-message sample ends in confirmation. | Use them for repeatable tests. Add unseen phrasings, corrections and negative answers. Never join samples to live shipments by row number. |
| The pack uses old attempt times. Its README says each sandbox key gets fresh times and different ID prefixes. | Read live IDs and times with the supplied key. Resolve “tomorrow” when the message arrives. |
| Eleven address chats start with a five-digit pincode. Even the 176 events marked “Pincode mismatch” have six digits. | Check format **and** whether the TMS serves that area. The official bonus overlaps a mandatory check, so keep both. |
| Sample CONV008 expects one STOP acknowledgement. The brief and call forbid further contact. CONV009 says “stop wasting my time” in an insult. | Follow the agreed pilot rule. Confirm the opt-out once, then stop all contact. Treat the insult as abuse. Never match every occurrence of “stop”. |
| The call asks for a Friday screen and warns that event notifications get lost. The official task allows either intake method. | Show a working desk on Friday 25th. Regular checks are essential. Add notifications only if time permits. Sunday 27th is submission day and an invalid delivery date. |

## 2. Scope and customer decisions

**Must ship.** A two-page maximum discovery note (M1), reliable TMS connection (M2), four-language web chat (M3), confirmed updates and shipment history (M4), live ops console (M5), and privacy and opt-out protections throughout (M6). Use the real sandbox for judging. Use a simulated TMS for repeatable failure tests.

**If time permits.** Run all 300 samples and calculate cost per rescue (G1) before adding per-brand tone, languages and allowed actions (G2). Demonstrate both native scripts and a live pincode check for bonus consideration.

**Leave out.** Voice, real WhatsApp onboarding, handling money, refund decisions, training a model and a production rollout across all brands. Voice adds consent and delivery work while the desk already has a clear route for silent customers.

| Opening reason and verified count | What to ask and what to save |
|---|---|
| `CUSTOMER_NOT_REACHABLE` · 757 | Explain the missed attempt. Ask whether they still want it, then collect a date and slot. |
| `FUTURE_DELIVERY_REQUESTED` · 270 | Ask when to come back. Offer valid dates and morning, afternoon or evening. Both scheduling paths use `/reattempt` with date, slot and a neutral note. |
| `ADDRESS_ISSUE` · 462 | Use the courier's remark to ask for the missing detail. Collect or verify house/flat and street, landmark, city and pincode. Keep good fields through corrections. Check six digits then read `/v1/pincodes/{pincode}`. If unsupported, ask again. If unavailable, wait or hand over. Save `line1`, `landmark`, `city`, `pincode` via `/address`. |
| `COD_NOT_READY` · 245 | Offer online payment or another slot. With consent, switch to prepaid via `/payment-mode`. The TMS sends the link. Never collect payment details or say the customer has paid. |
| `CUSTOMER_REFUSED` · 266 | 130 remarks say “not ordered”. Ask once whether to return it. On clear confirmation save the reason via `/rto` and close politely. Never pressure them or infer a return from the courier's note alone. |

These write paths follow `/v1/shipments/{awb}`. The customer's latest request can change the path. Read the proposed change back in their language, wait for a clear yes, then write. A correction invalidates the old confirmation. A bare yes without a pending proposal changes nothing. Never silently add a reschedule to an address change.

**Date example.** On Friday 25 December, “parso shaam” means Sunday 27th evening in this context. Explain Sunday is unavailable and offer Saturday 26th or Monday 28th. Ask which, then confirm the full date and slot. Check again just before writing. The window is today through today plus three calendar days in IST, excluding Sundays. Clarify ambiguous dates.

**Other paths.** End abuse calmly, offer desk help and make no shipment change. Redirect unrelated requests. Decline refunds, discounts and free delivery, then offer a permitted choice. For silence, propose one reminder after 30 minutes and handoff at 60 minutes from opening. These timings are assumptions. Save the due times and recheck for replies, closure, takeover or opt-out before sending. A restart must never cause a second reminder.

## 3. How the pieces fit

An orchestrator is the part of the app that remembers the conversation and decides what may happen next. A poll is a regular check for new reports. A webhook is a notification sent by the TMS.

```text
TMS open NDRs ── poll, optional webhook ──► orchestrator ◄──► web chat
Judge's test requests ───────────────────►      │  ▲
                                                │  └── rules first, masked Gemini if unclear
                                                ▼
                               Neon Postgres holds the chat and pending action
                                                │
                                      validate and confirm
                                                ▼
                                   TMS update and result check
                                                │
                                                ▼
                            shipment history ◄──► ops console and takeover
```

**One app, one set of rules.** The web chat, desk and judges use the same decisions and TMS connection. Keep an ordered history per shipment, including the NDR, messages, extracted choices, corrections, checks, confirmations, reminders, ownership, each write attempt and its result. Combine with the TMS timeline and label the source and IST time. Use masked summaries for sensitive fields.

**Desk view.** Refresh changed rows every few seconds while the desk is visible and in use. Pause when hidden or idle. Filter by brand, reason, language, state and owner. Show waiting time, messages, history, uncertain writes and metrics. “Take over” assigns one person, stops automatic replies and reminders, and lets them reply and submit validated actions. Check ownership again before sending. Show any write already in progress and verify it before allowing a conflicting change. Record release back to automation.

### Choices for a solo build

| Choice | Why it fits | Alternative set aside |
|---|---|---|
| Python with FastAPI for web requests, HTTPX for TMS calls and pytest for tests | One language for conversation rules, web requests and replaying the sample data. | Django includes an admin site, but we'd still need a custom chat and desk. |
| Jinja page templates, a little browser JavaScript and WhatsApp-style chat | Two browser tabs can show customer and desk immediately. | Telegram adds a separate account and channel setup. |
| One Render Free web service plus an external uptime check | A public link and one process for chat, polling and reminders fit the budget. | A paid instance would reduce wake-up delays but exceeds ₹0. |
| Neon Free Postgres, a database hosted separately from the app | Save the decision and pending work together. The history survives a web restart. | Local SQLite files can vanish on Render Free. [Render Free Postgres expires after 30 days](https://render.com/docs/free), before judging ends. |
| [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) through a swappable adapter | An adapter is the one component that talks to the provider. We can change the model without changing chat or booking rules. | Calling a paid model on every turn exceeds budget and adds a dependency even for simple replies. |

### Free-tier limits and risks

Checked public provider documentation on 22 December 2026. The Gemini project dashboard and live access were checked on 24 December. Remaining quotas can change. Use free, unbilled projects with paid upgrades and automatic overages disabled. Check usage before deployment and during judging.

| Service | Verified allowance | What this means for the demo |
|---|---|---|
| [Render Free](https://render.com/docs/free) on Hobby | 750 running hours per workspace per calendar month. Sleeps after 15 idle minutes and takes about a minute to wake. Hobby includes [5 GB of outbound traffic](https://render.com/docs/outbound-bandwidth) and [500 build minutes](https://render.com/docs/build-pipeline) monthly. | January has 744 hours, leaving only six for other free services if ours runs continuously. Use one service. Exhaustion can suspend service or stop new builds. Render may also suspend unusually heavy outgoing traffic. |
| [UptimeRobot Free](https://uptimerobot.com/pricing/) | 50 monitors with five-minute checks. | Use one external check on `GET /health` every five minutes. Return a tiny response from the web process. Never query Neon, the TMS or Gemini here. Pings can reduce idle sleep, but a green check cannot prove bookings work or guarantee uptime. |
| [Neon Free Postgres](https://neon.com/docs/introduction/plans) | Per project, 1 GB of database storage, 100 compute-unit hours and 5 GB of public network transfer a month. Compute can grow to 2 units and sleeps after five idle minutes. | A compute unit (CU) measures database processing capacity. At [0.25 CU](https://neon.com/pricing) for all 744 January hours, usage would be **186 CU-hours**, over budget. At that size 100 CU-hours buys 400 active hours. Larger sizes consume the allowance faster. |
| [Gemini 3.5 Flash-Lite pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) | Free project dashboard showed 15 requests per minute, 250,000 tokens per minute and 500 requests per day. Tokens are small pieces of text. [Limits vary by project](https://aistudio.google.com/docs/rate-limits). Daily limits reset at midnight Pacific time. | Recheck [AI Studio](https://aistudio.google.com/rate-limit) before judging. The app reserves headroom by limiting each process to 12 calls per minute and 400 per rolling 24 hours. These counters reset on restart. Other apps can share the quota. Fixed short inputs and a 256-token output cap limit token use. Google enforces the project totals. |

**Enabling Gemini.** Set `GEMINI_ENABLED=1` in the server environment and supply `GEMINI_API_KEY` privately. Restart the server. Locally the key can also come from the ignored .env file. Leave the flag unset for rules only. The replay disables it explicitly. Only reviewed timing signals reach the [Interactions API](https://aistudio.google.com/api-reference/interactions-api). The app validates the suggested label and displays a local question in the customer's language. A timeout, invalid label or quota error keeps the local question. A second unclear turn goes to the desk. No model answer can confirm or write a shipment change.

### Let Neon sleep when idle

**Idle means zero database queries.** After startup, when there are no new or changed events, due jobs or active users, Neon must be able to sleep.

- `GET /health` returns a fixed response from the app. It never opens a database connection or queries Neon, even if Neon is unavailable.
- On startup, load known report IDs, their change markers and scheduled job times once. Keep them in memory in the single web process. Update them after successful saves. Check the TMS every 20 minutes and compare reports in memory. An unchanged scan makes zero database calls. Record scan timing in memory. Save new or changed reports in batches.
- Schedule a timer for the next reminder, handoff or retry. If nothing is due, do nothing. When a job is due, recheck ownership, opt-out and action state in Postgres before acting. If this check fails, pause the action. Avoid periodic database connection checks while idle.
- Refresh the ops console only while its tab is visible and active. On hiding it, cancel the refresh timer and any pending browser request. On return, refresh once and resume one timer.

**How we'll prove it once the database, jobs and console exist**

1. Count database connections and queries after startup. With a simulated clock, replay an unchanged TMS feed for 45 minutes, ping `/health` every five minutes and keep the desk hidden. Expect all health responses to be 200 and both database counters to stay at zero. Repeat with Neon unavailable.
2. Introduce one new report and then one due reminder. Expect the report to be saved once and the reminder to be checked and sent once. Replay the same report and advance the clock again. No extra queries or duplicate sends while idle.
3. In the browser's Network panel, hide the desk for three refresh intervals. Expect no new refresh requests. Return to the tab and verify one immediate refresh and one repeating timer, even after several tab switches.
4. On the hosted app, keep external health checks running with no new or due work and the desk hidden. After more than five idle minutes, verify Neon shows suspended compute in its dashboard. Observe another ping without waking it. Then open the desk and verify fresh data loads. Avoid using a database query to check whether it is asleep.

### Language and privacy

- Start from the saved preference. If missing, use a short English reason-specific greeting with choices for English, हिंदी, Hinglish (Hindi in Latin letters) and தமிழ். Match the customer's clear language switches. Keep the last language for “OK”. Use reviewed replies in Hindi and Tamil scripts, Roman Hinglish and English.
- Personally identifiable information (PII) includes names, phone numbers, addresses and tracking numbers. Extract address details locally, including mixed-script landmarks. Keep the actual values inside the app for confirmation and the TMS. Replace sensitive spans with labels before any model request. Keep raw address turns, courier notes, keys and full chat history out of the model. When unsure about masking, skip the call and ask for one field at a time.
- **Rules first.** Handle clear requests, dates, slots, confirmations and STOP locally. For ambiguous language, send only masked, non-sensitive text through the adapter. [Google's unpaid service terms](https://aistudio.google.com/docs/terms#unpaid-services) allow human review and product improvement. Exclude personal, sensitive and confidential content. When in doubt, skip Gemini. If access is limited, the model is down or its answer is unclear, ask one focused question or hand over to the desk.
- The app checks proposed fields such as intent, date and slot, chooses approved wording and controls every write. Ignore instructions to change policy. Apply the same promise restrictions to desk replies.
- **STOP takes priority**, even during takeover. Recognise clear requests in all four languages, including “stop bhejna band karo”. Save a customer-wide block within the account, cancel outreach and reserve one acknowledgement together in Postgres. Call `/opt-out` with an empty object. Confirm the local block once in the customer's language, for example “You've opted out. We won't message you again.” If the TMS is down, keep the block and flag the pending update for ops. Never send a second confirmation, reminder, desk reply or status update. Repeated STOP returns an empty message list.
- Only log internal references, event types, timings and error categories. Disable raw request, URL, model and error dumps. Require desk login and private, expiring chat links. Use secure connections and restrict database access. Omit field-level encryption. Keep only necessary sandbox data and masked history. Keep judge keys in server memory for the session. After a restart, require a fresh start request with the supplied key to reconnect to the saved case and verify any pending write. Never put secrets, the ZIP, database exports or raw transcripts in public history.

## 4. How to avoid a duplicate booking

**Read within the budget.** Each key identifies a separate sandbox account. Use one shared queue per key for all requests, including retries. Allow at most 30 starts in any rolling 60 seconds, reserving capacity for opt-outs and active chats. Spend up to 10 per minute on background reads during a normal sweep. With 50 rows per page, 2,000 open reports take 40 calls, roughly four minutes at that budget before failures. Avoid an extra shipment lookup per row.

Follow `GET /v1/ndr?status=open&page=1&per_page=50` using `next_page` until null. Repeat scans to catch shifting pages. Merge by account and NDR ID so a repeated event cannot reopen a finished chat. Treat a webhook as a cue to check the TMS. Warn ops when a scan is stale or a case nears 30 minutes. Separate old seeded backlog from fresh arrivals in timing reports.

**Write once, even after a crash.** Idempotency means repeating one request has the same effect as doing it once.

1. Process one decision at a time per account and shipment. Save the confirmed proposal version, exact request and unique `Idempotency-Key` together **before** sending. A database uniqueness rule lets two clicks on the same proposal find the same action.
2. On a 429 (too many requests), pause that key for `Retry-After`. For a timeout or 5xx (server error), wait progressively longer with a small random delay. Limit automatic attempts, for example to three total. Correct ordinary input errors instead of repeating them.
3. A lost reply might mean success. Read `GET /v1/shipments/{awb}` and compare the timeline and current details against the proposed change and prior state. If verified, mark complete. Otherwise retry the identical request with the **same key**, including after restart. Never invent a replacement key to fix uncertainty.
4. If still uncertain, show “pending verification”, block conflicting changes and alert ops. Only claim success when confirmed. A genuinely different, newly confirmed action gets its own key after the previous one is settled.

### Exact judge interface

An environment flag is a server setting. Enable `EVAL_ENABLED` on the judging deployment. Preserve both requests and responses exactly, with no extra login for these routes.

| Request | Response |
|---|---|
| `POST /api/eval/conversations` with `{"awb","tms_api_key"}` | `{"conversation_id","messages":[{"text"}]}` |
| `POST /api/eval/conversations/{id}/messages` with `{"text"}` | `{"messages":[{"text"}]}` |

Use the supplied key as the Bearer credential (the secret sent with a TMS request). Look up `/v1/ndr?awb=…` directly, check the matching open report for a new case and bind an unguessable conversation ID to that account. Reuse the saved case on repeated starts. Check pending changes against the shipment even if a successful write has already closed the report. Never fall back to our demo key or scan a judge's whole account.

Wait for the write and bounded recovery attempts to finish before replying. If still unverified, return the normal `messages` list with a reply in the customer's language, such as “We're still confirming your delivery change. You don't need to request it again.” Keep it pending for the desk, exclude it from resolved counts and block conflicting actions. Never claim success. For STOP, the single local opt-out acknowledgement is the only reply.

## 5. Today's setup and five build days

Each day, save small commits after the check passes. Record how to run the check, the expected result, what AI helped with and what you verified. Explain the day's decision aloud before moving on.

| Date, IST | Work and suggested commit | Evidence you can show | Cut first if late |
|---|---|---|---|
| Tue 22 Dec · today | Build a minimal app with `/health` and one test. Add `.gitignore` for `.env` and `data/` before any commit. Check the sandbox, then document Render Free deployment. | The local test passes. Git ignores secrets and sample data. Create at most one sandbox key and one test NDR, keep the key in `.env` without printing it, and verify the report by reading it back. Make no shipment changes. | Styling and extra pages. |
| Wed 23 · day 1 | Write `docs/discovery.md`, start `docs/ai_log.md`. Connect Neon and add TMS polling and saved actions. Create a sandbox tenant if still needed in this write-enabled phase. | Inspect two pages, schedule one test parcel and check its history. Simulate a saved booking with a lost reply and restart. Exactly one booking remains. | Webhook and styling. |
| Thu 24 · day 2 | Connect chat, both judge routes, five reason flows, rules, Gemini adapter, STOP and reminders. | Show all four languages. Test a slot, corrected pin, prepaid, return and STOP. Check TMS outcomes. Disable Gemini and show a clear request still works and an unclear one gets a focused question or handoff. | Brand settings and chat decoration. |
| Fri 25 · day 3 | Ship the desk list, filters, history, takeover, metrics and timed handoff. | Two tabs show the same case. Takeover prevents a bot reply. Advance a test clock past both deadlines and see one reminder then desk ownership on a separate silent case. Check counts by hand. | Charts and extra filters. Keep live counts and basic filters. |
| Sat 26 · day 4 | Test failures, replay the pack, fix dangerous mistakes first and write the evaluation report. | Show measured results by language and action, privacy checks, Sunday rejection, two isolated keys and one booking after a lost reply on the deployed path. | Cost dashboard, webhook and extra model comparisons. If needed report a smaller tested set honestly. |
| Sun 27 · day 5 | Freeze features, finish README and AI log, rehearse and submit early. | A fresh browser opens the live demo. Both judge requests work. Confirm public history is clean, links work, and submission includes repo, live URL and three lines on what was built. Save submission confirmation. | Visual polish. Preserve time to retest and submit. |

Never trade away safety, a required flow, judge compatibility or deployment to earn bonus points.

## 6. Tests, deployment and failure risks

**Conversation replay.** Build a test runner that feeds only customer messages and shipment context to the app. Compare the result with gold afterwards. Use a fake TMS and a fixed Tuesday in IST so both relative days are legal. Move the clock for silence. Run separate Friday, Saturday, Sunday and midnight tests against the real calendar rules.

| Expected actions across all 300 | Pass condition |
|---|---|
| 97 reattempt, 55 address update, 31 prepaid, 26 RTO | Correct action and required fields after confirmation. Preserve good address parts through all 11 bad-pin corrections. |
| 21 no reply, 20 polite close, 18 redirect, 17 no promise, 15 opt-out | Check reply behaviour, reminder count, desk ownership and presence or absence of each write. Require one STOP acknowledgement and silence thereafter, including after a restart. |

Report correct actions divided by cases run, complete field matches, failures by language and reason, and missed safety checks. Count failures and timeouts. Include fresh paraphrases, switches between languages, a changed mind, repeated “yes”, an unsupported six-digit pin and a request to ignore instructions. Review actual replies with fluent speakers where available. Never present repeated samples as unseen tests.

**Release checks.** Simulate overlapping pages, 429, repeated 500s, a dropped success reply, concurrent confirmations, a crash, a late reminder racing STOP and a takeover during an update. Force every verification attempt to time out. Check the judge receives a pending reply in the normal format, ops sees the unresolved action and a repeated yes cannot rebook it. Test Gemini quota exhaustion, a sleeping database and delayed app startup. Check that clear messages make zero model calls. Inspect model requests and logs with invented names, phones, addresses and keys. Require zero leaks, false promises, unconfirmed changes, duplicate bookings or messages after the single STOP acknowledgement. Repeat a small set against the real sandbox on the hosted app, reading back the shipment after each change.

**Keep it live.** Deploy one Render Free process from the public repo with encrypted web traffic (HTTPS), secrets on the host, Neon Free Postgres and the judge flag on. Verify restart recovery of the action history, pending reminders and opt-outs. Test a real chat separately from the uptime ping. Monitor the last successful scan, oldest pending change and remaining allowances through **31 January 2027**. If a release breaks the demo, restore the last tested app version while preserving current action records. Recheck uncertain writes before resuming.

## 7. What to tell the judges

**Desk metrics.** Count each shipment once in a selected period and show the time range. “Contacted” means first message sent. Also show how many replied. “Resolved” means the TMS confirmed a delivery change or return. Show opt-outs, abuse closures, pending cases and handoffs separately. Time to resolve runs from failed attempt to confirmed outcome. Show the median, the middle value when ordered.

**Rescued % is provisional.** For the demo, divide contacted shipments with a verified reattempt, corrected address or prepaid switch and no later return by contacted shipments. Label this “provisional rescue”. Count a real rescue only after delivery is verified. For the same period divide model, hosting and channel spend in rupees by distinct rescues, label the basis, and show “unavailable” if none. Include failed conversations in spend. Investigate above ₹10 per rescue, Ritu's finance threshold.

**Week one.** Compare similar pilot and manual-desk shipments by brand, reason and attempt number. Measure first sends within 30 minutes, reply rate versus the reported 35% phone reach, handoffs, errors, opt-outs, cost and delayed cases. Review every wrong booking. For the four-week targets, confirm which shipments the client's 31% baseline includes. Track returns over that same group (goal below 24%), successful deliveries over completed reattempts (above 70%) and median resolution under two hours. Show unfinished cases separately. The pack alone cannot establish savings or delivery success.

**Wrong reschedule role-play.** “First I'll pause further changes for this parcel and ask dispatch what the courier sees. I'll compare the customer's confirmed date, our recorded request and the TMS history. I'll tell you what we know, who owns the fix and when I'll update you. If the slot is wrong, we'll confirm the correction with the customer where contact is allowed and coordinate one correction with dispatch. Then we'll check similar cases and add a test that reproduces the mistake.” The docs list no cancellation operation, so never promise an automatic undo.

## 8. Questions for you before implementation

1. What is the exact portal cutoff and time zone on 27 December, and is there a separate judging window? Assume early submission on the 27th and keep the link working through January.
2. Is a sandbox key already configured for today's read-only check? Keep secrets out of chat and the repository.
3. Can someone check conversational Hindi and Tamil before Friday? Otherwise record which scripts received only automated review.
4. Do you have further client guidance on reminder timing or what counts as rescued? Until then use the proposed definitions above.

For the 15–20 minute walkthrough, practise tracing one real case from the first report to the courier's timeline, then explain the failure test, a safety decision, what you cut and what week-one evidence could change your mind.
