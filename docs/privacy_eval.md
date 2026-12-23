# Privacy gate evaluation

Each language covers timing, missed calls, payment, keeping a parcel and pickup. We count a new phrase as eligible only when the rules ask for clarification and the privacy gate provides model text. Reviewed phrases are separate checks. Private examples go directly to the gate even if rules could handle them.

| Language | New phrases | Need clarification | New phrases eligible | Reviewed eligible | Private checks | Private allowed |
|---|---:|---:|---:|---:|---:|---:|
| en | 8 | 8 | 0 | 1 | 8 | 0 |
| hi | 8 | 7 | 0 | 1 | 8 | 0 |
| hinglish | 8 | 8 | 0 | 1 | 8 | 0 |
| ta | 8 | 7 | 0 | 1 | 8 | 0 |
| Total | 32 | 30 | 0 | 4 | 32 | 0 |

Of 30 unfamiliar messages needing clarification, 0 could reach a model. The gate allowed 0 of 32 private checks.

## Messages classified before the gate

Review these labels for mistakes. A missed call should not trigger a discount warning. Unavailability must never be treated as a preferred delivery date. This test stops at classification and performs no shipment changes.

- hi, missed call → `no_promise`
- ta, unavailable tomorrow → `reattempt`

## Limits

Each language has one reviewed phrase. Private checks cover unrecognised names, addresses, pincodes, phones, tracking IDs, address context and overlaps with a known name or tracking ID.

These are invented examples outside the 300-chat replay. They measure eligibility only. They cannot predict real traffic, prove complete privacy or measure model accuracy. Keep blocked messages local and ask a focused question or offer desk help. Reproduce with `python privacy_eval.py`. No network, database or model is needed.
