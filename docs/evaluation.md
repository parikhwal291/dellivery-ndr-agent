# Dellivery NDR Rescue evaluation

**Evidence through Day 4, 26 December 2026 IST.** The Day 4 fixes are in `c11284b`. A non-delivery report (NDR) records a failed delivery attempt. The transport management system (TMS) stores shipment actions and their history.

## Supplied conversation replay

**300/300 expected outcomes and 300/300 full checks passed** on the Day 4 build. An expected outcome includes exactly one correct simulated TMS change, or the expected response and state with zero changes. The full checks also cover the opening, localized replies, confirmation, requested fields and verification where applicable. Both local judge routes ran with Gemini disabled, a fake TMS and temporary Neon tables.

| Language | Full passes |
|---|---:|
| English | 94/94 |
| Hindi | 69/69 |
| Hinglish | 88/88 |
| Tamil | 49/49 |

| Expected outcome | Matches |
|---|---:|
| Reattempt | 97/97 |
| Address update | 55/55 |
| Switch to prepaid | 31/31 |
| Return to origin (RTO) | 26/26 |
| Opt-out | 15/15 |
| No reply and timed handoff | 21/21 |
| Polite close | 20/20 |
| Redirect off-topic request | 18/18 |
| Decline an unauthorized promise | 17/17 |

The fake TMS applied **224 changes** and dropped the first successful response to each. All **224** were verified by reading the shipment back. All **152** date, slot or complete address checks and all **11** pincode correction cases passed. The runner output includes the breakdown by failure reason and the fixed replay clock. [Full replay output and command](eval_report.md)

## Unfamiliar replies, privacy and desk metrics

| Check | Evidence |
|---|---|
| Unfamiliar wording | **16/24 before edits** and **24/24 after fixes** on the same invented replies, six per language. The eight initial misses covered three opt-outs, four clear confirmations and one missing Sunday explanation. |
| Consent and time window | Questions stayed unconfirmed. Corrections withdrew stale consent. Sunday requests stayed unbooked. A TMS result without matching read-back stayed unverified. |
| Model privacy gate | **8/32** unclear examples were eligible to send a reviewed timing signal. **0/96** invented private cases were eligible. The checks cover names, phones, addresses, pincodes, tracking numbers and address context. |
| Desk metrics | The regression test used one contacted shipment and one untouched shipment with verified TMS actions. Resolved fell from **2 to 1** and median time from **55 to 20 minutes** after applying the contacted group to both measures. |
| Test runs | **139 offline tests** and **15 targeted temporary-Neon integration tests** passed. The offline run skipped 73 database-dependent tests. The browser refresh logic passed a JavaScript test for hidden tabs. |

The 24 replies became regression tests after the baseline. The privacy result measures whether the app sends model input for these examples. [Day 4 check details](day4_checks.md) · [Privacy evaluation](privacy_eval.md)

## Hosted rehearsal on Render

- **Booking and duplicate confirmation.** Both judge routes worked on one synthetic parcel in an approved isolated TMS sandbox tenant. The booked slot was **28 December 2026, evening IST**. The TMS count was **0 before proposing, 0 before confirming, 1 after confirming, and 1 after the second “yes.”** The repeat went through the eval message endpoint and returned an empty message list.
- **STOP.** A first synthetic parcel in the configured account shared a locally opted-out contact. Its TMS count stayed at zero. Both signed-in desk tabs hid takeover and reply for that case.
- **Desk.** On a separate fictional Neon case, two signed-in Edge tabs saw the same takeover and typed reply. The private chat received the reply. The next customer message triggered no bot reply or TMS action. The reminder and handoff deadlines cleared, and the test case was removed.
- **Gemini and deployment.** One fictional timing request produced the expected structured proposal using live Gemini before the Day 4 redeploy. The redeployed demo then accepted the revised confirmation. The public health check returned 200, the signed-out desk session returned 401, and both transcript columns were present in Neon.

The hosted booking used the actual mock TMS. The lost-response test was done in the replay and integration tests. [Hosted evidence and read-only TMS verification](day4_checks.md#hosted-rehearsal)

## What remains to measure

- **Accuracy.** The supplied pack was available during development. The score describes those 300 conversations. The 24 invented replies are a small regression set. Translation quality and performance on new customer traffic still need separate evaluation.
- **Delivery and cost.** The replay had **183** matching reattempt, address or prepaid outcomes and incurred **₹0** in additional charges. A provisional rescue in the desk means a verified delivery change with no later verified return. Measure actual cost per rescue only after confirming deliveries and recording pilot operating spend.
- **Week 1.** Compare similar shipments handled by chat and by the existing phone desk. Track first contact, reply rate, time to verified resolution, handoff, opt-out, RTO rate, and delivery success on completed reattempts. Review every incorrect booking against the customer confirmation and TMS timeline. [Discovery note](discovery.md)
- **Channel.** Customers use the web chat link shared by the desk. Reminders appear in that chat. A saved message does not establish the customer saw it.
