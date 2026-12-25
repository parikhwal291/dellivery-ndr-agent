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

## Hosted rehearsal

- Render returned 200 for health and the desk screen. The desk returned 401 while signed out, and two independent sessions could sign in and load the case list. Both transcript columns were present in Neon.
- One fictional timing request produced the expected live Gemini proposal. After redeploying the Day 4 build, the live demo also accepted “That works for me!” and resolved its simulated booking.
- The first new test parcel in the configured account inherited an existing STOP block. Its TMS timeline stayed at zero bookings. Both signed-in Edge tabs showed the blocked case with takeover and reply hidden.
- A separate, approved sandbox tenant handled the live booking on **28 December 2026, evening IST**. Both deployed judge requests worked. TMS counts were **0 before proposing, 0 before confirming, 1 after confirming and 1 after the second “yes.”** The second confirmation went to the eval message route and returned an empty message list.
- With an approved temporary fictional case in Neon, the first Edge tab took over and the second showed desk ownership after refresh. A single typed reply appeared in both tabs and in the private customer chat. The next customer message produced no bot reply or TMS action. Both reminder deadlines were cleared. The fictional desk case and its related rows were removed afterward.

### Verify the booked parcel again

The isolated tenant key and parcel are in the ignored local `.env.render-isolated.json` file. Run this read-only check from the repository in PowerShell. It prints the count and slot while keeping the key and tracking number private.

```powershell
@'
import json
from pathlib import Path
from tms_client import TMSClient

record = json.loads(Path(".env.render-isolated.json").read_text(encoding="utf-8"))
with TMSClient(record["key"]) as tms:
    shipment = tms.shipment(record["awb"])

count = sum(event.get("event") == "REATTEMPT_SCHEDULED" for event in shipment["timeline"])
booked = shipment.get("next_attempt") or {}
if count != 1 or (booked.get("date"), booked.get("slot")) != (record["date"], record["slot"]):
    raise SystemExit("The recorded booking does not match the current TMS timeline.")
print(f"Verified {count} TMS reattempt for {record['date']} {record['slot']} IST.")
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
```

## Day 5 submission checklist

1. Freeze features. Finish the public README with the architecture, local setup, Render URL, judge route formats, evidence and current limits. Link the [evaluation report](evaluation.md) and the [discovery note](discovery.md).
2. Check the public repository and Render's live revision. Review tracked files and Git history for credentials, pilot data and raw transcripts. Keep `.env`, the isolated booking record, the pilot pack and the ongoing AI log local. An earlier AI-log version appears in Git history and needs review before submission.
3. From a fresh browser, open the homepage and `/health` and check the ops sign-in. Keep `EVAL_ENABLED=1` on the judge deployment. Reopen the completed synthetic case through the eval start route and send a repeat “yes” through the eval message route. Use the saved read-only TMS check to confirm the count stays at one.
4. Rehearse a 15–20 minute walkthrough. Explain the five failure reasons, one safe multilingual booking, STOP, desk takeover and how a lost response is verified. For the wrong-reschedule role-play, show the confirmed slot and TMS timeline, explain the mistake to ops and describe how you would coordinate a correction.
5. Submit the public GitHub URL, live Render URL and three lines describing the build. Submit early on 27 December IST, save the submission confirmation, and keep the live link available through 31 January.
