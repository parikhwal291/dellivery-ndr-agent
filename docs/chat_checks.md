# Day 2 customer chat checks

The customer chat and both judge endpoints use the same conversation logic. A browser session can access one case. The public demo has a simulated transport system. Private links use the server's configured sandbox account. The desk view is a later milestone.

## What we measured

| Check | Result | Limit |
|---|---|---|
| Gemini question selection | The first live trial matched 3 of 4 intended labels. After a weekday prompt fix and a check for incompatible labels, the repeat matched 4 of 4. | These four invented timing signals informed the fix. This is a repeatability check on familiar examples. |
| Browser with Gemini enabled | In local Edge, a request to come later produced the later-slot question. STOP gave one acknowledgement and the composer stayed blocked after reload. | Temporary Neon tables and a simulated shipment. No live courier action. |
| Browser layouts | The desktop view at 1230 × 810 and phone view at 380 × 780 fit without horizontal scrolling. | Desktop browser emulation. |
| Four languages | Simulated model decisions displayed the approved English, Hindi, Hinglish and Tamil questions. | Template selection does not measure translation quality. |
| Private links | An imported fictional case started once, reloaded and accepted a desk handoff. Modified and expired links were rejected. | The configured courier was replaced by a fake for the test. |
| Safety | A stale confirmation was rejected. Invalid and unsupported pincodes stayed unconfirmed. The approved address disappeared from history after confirmation. | The actual address remains in the structured shipment update. |
| Deployed service before publication | The existing Render health route returned HTTP 200 and the homepage returned 404. | Verification of the new homepage requires deployment. |

The [rules-only replay](eval_report.md) and [privacy checks](privacy_eval.md) answer separate questions. We do not treat 300 replay matches as a Gemini accuracy score.

## Repeat safely

Use a test database with the project schema, the existing virtual environment and the following PowerShell commands. The tests use isolated fictional records in Neon and remove them after each case. Model and courier calls are simulated. The Google DNS setting is optional.

```powershell
$env:RUN_NEON_TESTS="1"
$env:NEON_GOOGLE_DNS="1"
$env:GEMINI_ENABLED="0"
$env:CHAT_WORKERS="0"
.\.venv\Scripts\python.exe -B -X utf8 -m unittest tests.test_customer_chat tests.test_gemini -v
```

Expect 17 passing tests. Follow the [manual browser and deployment checks](deployment.md#7-customer-chat) for the live model and hosted site. Avoid using real names or addresses. A successful simulated change is not evidence of a delivered parcel.
