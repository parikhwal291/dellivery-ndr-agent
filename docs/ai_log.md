# AI assistance and verification

## 22 December 2026

I used Codex to help plan and build the pilot. The checks below describe what we verified during the session.

| Work | AI contribution | Check and result |
|---|---|---|
| Discovery and scope | Summarised the client brief and kick-off call, analysed the pilot pack and drafted the discovery note. | Recounted all five failure reasons in 2,000 records. Unreachable and later-delivery cases total 757 + 270 = 1,027. Checked the four-week targets against the brief. |
| Pilot decisions | Proposed a first response for missing language and identified a conflict between STOP instructions and sample CONV008. | I chose one opt-out confirmation followed by silence. The plan records this decision. Runtime checks are pending. |
| App skeleton | Drafted the FastAPI health route and its automated test. | The test passed locally. The deployed route returned HTTP 200 with the expected JSON. |
| Sandbox access | Helped create a sandbox account and one synthetic report, then wrote a read-only lookup script. | The authenticated lookup matched the saved shipment number and failure reason. Git ignored the local credentials and pilot data. |
| Deployment | Drafted the Render Free setup guide and researched hosting, monitoring, database and model limits. | Checked provider documentation and the public health response. The Gemini project quota and Neon idle behaviour still need verification. |

The discovery figures describe the supplied sample. Measuring delivery improvement requires follow-up outcomes from a live pilot.
