# Project memory: Dellivery NDR Rescue (India AI Open, Round 2, FDE Build)

Paste or attach this in any new chat. Keep it at the repo root. For Claude Code, add a CLAUDE.md containing `@AGENTS.md`.

## How to work with me
- I am new to this and learn quickly. Explain every plan, decision, tool choice and piece of code in plain language: what, why, and the alternative you rejected. Define new terms.
- Work in small steps. After each, tell me how to run it, what I should see, and what to commit.
- Before calling a module done, explain it back (there is a walkthrough on the code).

## Tools
- Builder: Codex (ChatGPT Plus): GPT-6.3 Astra for hard parts, GPT-6.2 Sol daily, GPT-6 Luna small edits. Only one agent edits the repo.
- Tutor and reviewer: Claude. Test paraphrases: Gemini. Backup: DeepSeek, Antigravity.

## Hard facts
- Deadline: 27 Dec 2026. Solo. Public repo created after 21 Dec; commit history is reviewed. Live link up until 31 Jan.
- Deliver: repo, live link, 3 lines on what was built. Then one 15-20 min AI walkthrough.
- Flow: TMS NDR (poll, optional webhook) -> orchestrator -> web chat -> TMS write-back -> ops console.
- TMS: https://d2fx6o52qv8n2b.cloudfront.net (Bearer key; 30 req/min/key; 429 + Retry-After; random 5xx; writes accept Idempotency-Key).

## Zero-budget build decisions (22 Dec 2026)
- ₹0 through 31 Jan 2027. Use free plans only. No paid fallback, billing upgrades or overages. See [the plan](docs/plan.md#free-tier-limits-and-risks) for sources, calculations and tests. Recheck actual usage in the account dashboards.
- One [Render Free web service](https://render.com/docs/free). Use an external [UptimeRobot Free](https://uptimerobot.com/pricing/) check every 5 minutes on GET /health. Check the web process only. Never call the database, TMS or model from this route. Sleep after 15 idle minutes, about a minute to wake, 750 running hours per workspace per month. Local files can disappear. A ping cannot guarantee uptime.
- Store conversations, ownership, opt-outs, reminders and write records in [Neon Free Postgres](https://neon.com/docs/introduction/plans). Per project, 1 GB storage, 100 compute-unit hours and 5 GB public transfer per month. Compute sleeps after 5 idle minutes. Batch work, wake for due jobs and avoid constant database checks.
- Product model: [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) (`gemini-3.5-flash-lite`), free tier only. Use a swappable adapter, one small component that isolates the provider. Verify project limits in [AI Studio](https://aistudio.google.com/rate-limit). Never assume a fixed quota.
- Rules handle clear messages first. Send only masked, non-sensitive text for ambiguous meaning. Skip the model if masking is uncertain. If limited, offline or unclear, ask one focused question or hand over to the desk. Only the app validates, confirms and writes.
- 22 Dec implementation milestone, still pending: app skeleton, /health and a read-only sandbox check. Use an existing key for an authenticated GET. If unavailable, record the public docs check separately. Creating a tenant is a write.

## TMS endpoints
- POST /v1/sandbox/tenants {"name"}
- GET /v1/ndr?status=open|closed&page=1&per_page=50 (next_page null at end; ?awb=)
- GET /v1/shipments/{awb}
- POST /v1/shipments/{awb}/reattempt {"date","slot":"morning|afternoon|evening","note"}
- POST /v1/shipments/{awb}/address {"line1","landmark","city","pincode"}
- POST /v1/shipments/{awb}/payment-mode {"mode":"prepaid"}
- POST /v1/shipments/{awb}/rto {"reason"}
- POST /v1/shipments/{awb}/opt-out {}
- GET /v1/pincodes/{pincode}
- POST /v1/webhooks {"url"}
- POST /v1/sandbox/ndr {"reason_code","language","customer_name"}

## Test hooks (exact; enabled by env flag)
- POST /api/eval/conversations {"awb","tms_api_key"} -> {"conversation_id","messages":[{"text"}]}
- POST /api/eval/conversations/{id}/messages {"text"} -> {"messages":[{"text"}]}, after the action and bounded recovery attempts finish.
- Tests can lose a successful write's response. Save the action and Idempotency-Key before sending. Reuse that key and check the shipment timeline. If still unverified, return a normal message in the customer's language saying the change is being confirmed. Keep it pending for ops, block conflicting writes and never claim success. For STOP, send only the one local opt-out confirmation.

## Rules that must never break (from the brief)
- No duplicate re-attempts; write-backs are idempotent.
- Re-attempt: today to 3 days ahead (IST), never Sunday.
- Mask personally identifiable information (PII) in model prompts and logs. Require desk login. Keep safe logs without raw messages, headers or secrets. Never commit or log API keys. Use secure connections and minimum storage. No application-level field encryption.
- Never promise refunds, discounts or free delivery.
- On explicit STOP, save the contact block immediately, cancel outreach and call /opt-out safely. Confirm once in the customer's language, then silence across bot, reminders and human takeover. Repeated STOP and restarts must never send a second acknowledgement.

## Reasons
CUSTOMER_NOT_REACHABLE, ADDRESS_ISSUE, FUTURE_DELIVERY_REQUESTED, CUSTOMER_REFUSED, COD_NOT_READY

## Gold actions in samples
reattempt, address_update, prepaid, rto, no_reply, close_politely, redirect, no_promise, opt_out
Languages: en, hi (Devanagari), hinglish, ta.

## Required docs
docs/discovery.md (max 2 pages), README.md, eval report, docs/ai_log.md (where AI helped and was checked).

## Status
- [ ] Repo and deploy skeleton
- [ ] TMS client and write-back
- [ ] Agent and eval hooks
- [ ] Console and safety
- [ ] Docs and submission
