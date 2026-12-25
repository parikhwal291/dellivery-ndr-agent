# Day 4 unfamiliar-message checks

## Baseline before any fixes

Ran 24 invented replies on commit `50de0eb` with Gemini disabled. There were six checks in each language. They covered a direct opt-out, a request to keep contact, a clear confirmation, an uncertain question, a correction and a Sunday request. The scheduling checks used a saved Saturday evening proposal and a fixed Friday clock in India.

| Language | Passed | Misses |
|---|---:|---|
| English | 3/6 | Opt-out, confirmation, Sunday explanation |
| Hinglish | 5/6 | Confirmation |
| Hindi | 4/6 | Opt-out, confirmation |
| Tamil | 4/6 | Opt-out, confirmation |
| **Total** | **16/24** | **8 misses** |

All four requests to keep contact stayed active. All questions and corrections avoided confirming a proposal. The English Sunday request was rejected safely, but the bot omitted the Sunday explanation because it did not parse the comma before “please.”

These invented examples are separate from the supplied 300-conversation replay. The scored baseline used explicit UTF-8 for Hindi and Tamil.

## After the fixes

All **24/24** unfamiliar-message checks passed, six per language. The same inputs are saved in `tests/test_unfamiliar_messages.py`. Additional checks confirmed that a question, a quoted or negated opt-out, and a qualifying correction do not authorize the unwanted action.

The desk metrics test used one contacted shipment and one untouched shipment with a successful TMS action each. Before the fix, the desk showed 2 resolved and a 55-minute median. After the fix, it showed 1 resolved and a 20-minute median. Resolved and median time now use the same contacted shipments.

The [300-conversation replay](eval_report.md) still matched all 300 outcomes after the fixes and verified all 224 simulated changes after lost responses. The offline run passed 139 tests with 73 database-dependent tests skipped. Fifteen focused integration tests then passed against temporary Neon tables and a fake TMS, including account isolation, address validation, unverified write-back, STOP and desk metrics. The JavaScript visibility test passed.

These checks used rules and simulated TMS responses. Hosted verification is a separate step. Send the second “yes” through the eval message endpoint there, because the customer chat disables its composer after booking.

Run the offline message checks from the repository in PowerShell.

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest tests.test_unfamiliar_messages tests.test_intents tests.test_scheduling
```
