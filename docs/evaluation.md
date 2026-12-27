# Dellivery NDR Rescue evaluation

**Evidence through 27 December 2026 IST.** A non-delivery report (NDR) records a failed delivery attempt. The transport management system (TMS) stores shipment actions and their history.

## Supplied conversation replay

**300/300 expected outcomes and 300/300 full checks passed** in the final local replay. For a write to match, the simulated TMS must show exactly one correct change with the expected fields, sequence and verification. A wrong delivery date fails even if the action was a reattempt. Cases requiring no change must produce the expected response and state with zero writes. Full checks also cover the opening, localized replies, confirmation and follow-up behaviour. Both local judge routes ran with Gemini disabled, a fake TMS and temporary Neon tables.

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

## Cost per rescue

**₹0.00 ÷ 183 = ₹0.00 per provisional rescue** in this replay. Each sample used a separate simulated shipment. The 183 full passes with a verified delivery change comprise 97 reattempts, 55 address corrections and 31 switches to prepaid. Returns, opt-outs and cases without a verified delivery change contribute zero to this count.

The cost input covers additional charges for all 300 conversations, including unsuccessful attempts. We supplied ₹0.00 because the replay used free database capacity, local requests, a simulated courier and no model calls. This input excludes staff time and existing equipment. The runner accepts the total in rupees through `--replay-cost-inr`, rounds the result to the nearest paisa and reports an unavailable unit cost when no shipment qualifies.

**Cost per delivered rescue is unavailable.** The pack ends before the next delivery attempt. For the pilot, add hosting, model, messaging and desk labour costs for the same shipment cohort, including failed contacts. Divide by the number of distinct assisted shipments subsequently confirmed delivered. Count each shipment once and investigate a cost above ₹10. [Pilot targets](discovery.md)

## Unfamiliar replies, privacy and desk metrics

| Check | Evidence |
|---|---|
| Unfamiliar wording | **16/24 before edits** and **24/24 after fixes** on the same invented replies, six per language. The eight initial misses covered three opt-outs, four clear confirmations and one missing Sunday explanation. |
| Day 5 wording | A second set of five messages per language improved from **16/20 to 20/20** on the same inputs. The fixes covered two missed opt-outs, a clear yes and clearing a deferred slot before a later yes. |
| Desk promises | Three fictional financial promises passed the original desk filter. After the fix, the signed-in reply route returned HTTP 422 for all three and stored zero operator replies in the rejection test. A separate ordinary reply reached the correct private chat. |
| Consent and time window | Questions stayed unconfirmed. Corrections withdrew stale consent. Sunday requests stayed unbooked. A TMS result without matching read-back stayed unverified. |
| Model privacy gate | **8/32** unclear examples were eligible to send a reviewed timing signal. **0/96** invented private cases were eligible. The checks cover names, phones, addresses, pincodes, tracking numbers and address context. |
| Desk metrics | The regression test used one contacted shipment and one untouched shipment with verified TMS actions. Resolved fell from **2 to 1** and median time from **55 to 20 minutes** after applying the contacted group to both measures. |
| Latest local tests | **152 offline Python tests** and **4 JavaScript tests** passed. The offline run skipped 74 database-dependent tests. Two focused desk tests passed separately using temporary fictional Neon cases. |

Both sets of invented replies became regression tests after the baseline. The privacy result measures whether the app sends model input for these examples. [Day 4 check details](day4_checks.md) · [Day 5 messages](../tests/test_day5_agent.py) · [Desk tests](../tests/test_ops.py) · [Privacy evaluation](privacy_eval.md)

## Hosted rehearsal on Render

- **Booking and duplicate confirmation.** Both judge routes worked on one synthetic parcel in an approved isolated TMS sandbox tenant. The booked slot was **28 December 2026, evening IST**. The TMS count was **0 before proposing, 0 before confirming, 1 after confirming, and 1 after the second “yes.”** The repeat went through the eval message endpoint and returned an empty message list.
- **STOP.** A first synthetic parcel in the configured account shared a locally opted-out contact. Its TMS count stayed at zero. Both signed-in desk tabs hid takeover and reply for that case.
- **Desk.** On a separate fictional Neon case, two signed-in Edge tabs saw the same takeover and typed reply. The private chat received the reply. The next customer message triggered no bot reply or TMS action. The reminder and handoff deadlines cleared, and the test case was removed.
- **Gemini and deployment.** One fictional timing request produced the expected structured proposal using live Gemini before the Day 4 redeploy. The redeployed demo then accepted the revised confirmation. The public health check returned 200, the signed-out desk session returned 401, and both transcript columns were present in Neon.

The hosted booking used the actual mock TMS. The lost-response test was done in the replay and integration tests. [Hosted evidence and read-only TMS verification](day4_checks.md#hosted-rehearsal)

## What remains to measure

- **Accuracy.** The supplied pack was available during development. The score describes those 300 conversations. Translation quality and performance on new customer traffic still need separate evaluation.
- **Desk wording.** The filter checks recognizable financial language in typed messages. It can reject legitimate payment discussions or miss unfamiliar phrasing. Operators should keep replies focused on delivery.
- **Week 1.** Compare similar shipments handled by chat and by the existing phone desk. Track first contact, reply rate, time to verified resolution, handoff, opt-out, RTO rate, and delivery success on completed reattempts. Review every incorrect booking against the customer confirmation and TMS timeline. [Discovery note](discovery.md)
- **Channel.** Customers use the web chat link shared by the desk. Reminders appear in that chat. A saved message does not establish the customer saw it.
