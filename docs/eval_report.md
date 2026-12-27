# Rules-only conversation replay

**300/300 outcome matches (100.0%)** and **300/300 complete passes (100.0%)**.

An outcome match requires the expected change exactly once, with the correct fields, write sequence and verified result in the simulated transport system. For cases without a change it requires the expected response and state with zero writes. A complete pass also checks the opening, reply templates in the sample language, confirmation before a change, shipment details and verification where applicable.

- The fake system applied 224 changes and dropped each first success response. The app read back the changed shipment in 224 cases.
- 152/152 date and slot or full address checks passed.
- 11/11 pincode correction cases passed in full.

## Cost per provisional rescue

**Cost per provisional rescue = ₹0.00 ÷ 183 = ₹0.00.**

The run uses ₹0.00 in additional charges across all 300 cases, including failures. The default assumes free hosting and database capacity, simulated delivery messages and zero model calls. Each sample represents one isolated shipment. Only full passes with a verified reattempt, address update or prepaid switch count. Returns and opt-outs are excluded.

Cost per delivered rescue is unavailable. The pack lacks subsequent delivery outcomes and pilot spend.

## Results by action, language and failure reason

| Expected action | Cases | Outcome matches | Complete passes |
|---|---:|---:|---:|
| address_update | 55 | 55 | 55 |
| close_politely | 20 | 20 | 20 |
| no_promise | 17 | 17 | 17 |
| no_reply | 21 | 21 | 21 |
| opt_out | 15 | 15 | 15 |
| prepaid | 31 | 31 | 31 |
| reattempt | 97 | 97 | 97 |
| redirect | 18 | 18 | 18 |
| rto | 26 | 26 | 26 |

| Language | Cases | Outcome matches | Complete passes |
|---|---:|---:|---:|
| en | 94 | 94 | 94 |
| hi | 69 | 69 | 69 |
| hinglish | 88 | 88 | 88 |
| ta | 49 | 49 | 49 |

| Failure reason | Cases | Outcome matches | Complete passes |
|---|---:|---:|---:|
| ADDRESS_ISSUE | 70 | 70 | 70 |
| COD_NOT_READY | 37 | 37 | 37 |
| CUSTOMER_NOT_REACHABLE | 101 | 101 | 101 |
| CUSTOMER_REFUSED | 45 | 45 | 45 |
| FUTURE_DELIVERY_REQUESTED | 47 | 47 | 47 |

## Failed checks

None in this run.

## How to repeat it

Run `python replay.py --google-dns --replay-cost-inr 0.00` from the repository with the pilot zip in `data/` and DATABASE_URL in .env. Omit the flag when normal DNS works. The flag resolves the direct Neon hostname through Google. Each worker uses temporary PostgreSQL tables on its own connection. They disappear on disconnect. The app uses both local judge routes and no model.

The supplied cases are familiar examples. We use Tuesday 22 December 2026 at 10 am India time for delivery dates, accept any six-digit pincode in the fake service and advance reminder deadlines in the database. STOP gets two extra messages to check silence. Template checks share app wording and cannot judge translation quality. This run excludes live deployment, restarts and unseen chats.
