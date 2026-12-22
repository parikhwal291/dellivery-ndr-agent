# Dellivery NDR rescue pilot

**Decision for the four-week pilot** — Can earlier contact help more customers receive their parcels without creating duplicate courier trips?

## Where deliveries break down

Dellivery reports that 18% of cash-on-delivery orders fail on the first attempt. Each failure creates a non-delivery report (NDR). A 40-person desk in Gurugram calls customers from a spreadsheet and reaches about 35%, often after the courier has marked the parcel for return. Each return to origin (RTO) costs the brand ₹150–₹200 in freight.

Customers need a quick way to correct details, choose a time or decline. Couriers need one accurate instruction for their next run. Fatima’s desk needs to see the conversation and take over. Ritu, the operations head, needs delivery outcomes and cost per rescue.

## What the pilot pack changes

Of 2,000 reports, 757 describe an unreachable customer and 270 request later delivery. One scheduling flow covers **1,027 reports (51.35%)**. Build it first and test what happens when a booking succeeds but its reply is lost. The other reports cover address problems (462), refusals (266) and cash unavailable (245).

Language is missing on 613 reports. Offer English, Hindi, Hinglish and Tamil, then follow the customer’s reply. Of the 2,000 reports, 1,015 concern a second attempt. The pack contains only failures, so estimating the overall return rate requires additional shipment records.

## Proposed workflow and boundaries

1. Check the transport management system (TMS) regularly for open reports. Start a WhatsApp-style web chat in the preferred language and ask about the specific failure.
2. Offer morning, afternoon or evening slots from today through three days ahead in India, excluding Sundays. For address corrections, verify the house number, street, landmark, city and whether the TMS serves the pincode. If cash is unavailable, offer a switch to prepaid. The TMS sends the payment link after confirmation.
3. Read the proposed change back and wait for confirmation. Ask once before returning a refused parcel. Record the outcome in the TMS and show its history on the desk’s live, filterable screen.
4. Send one reminder after silence, then transfer to the desk. Proposed timings are 30 and 60 minutes after opening. A human takeover pauses automation.

Voice calls, real WhatsApp integration, payment collection and full rollout across 2,000 brands are outside this pilot.

## What success means

| Measure | Definition and target |
|---|---|
| Timely contact | Aim to send a first chat within 30 minutes of every eligible failure. Count replies separately. |
| RTO rate | Returned shipments divided by shipments in the pilot group. Reduce 31% to below 24% within four weeks. Confirm which orders formed the original 31% before comparison. |
| Reattempt success | Deliveries on the next attempt divided by completed reattempts. Target above 70%. |
| Resolution time | From failed attempt to TMS-confirmed change or return. Target a median under two hours. Show outstanding cases separately. |

In week one, compare similar shipments handled by chat and by the phone desk, grouped by brand, failure reason and attempt number. Track handoffs and missed contacts. Treat confirmed delivery changes as provisional rescues. Verify final delivery before counting a rescue. Divide total pilot operating spend by distinct rescued shipments and investigate costs above ₹10 each.

## Risks and controls

- **Duplicate bookings.** Save a unique request key before sending. Reuse it on retries, check the shipment history and flag uncertain results for the desk. Review every wrong booking.
- **Slow or missed updates.** Share the TMS limit of 30 requests per minute per key. Prioritise active customers, retry temporary errors and alert the desk when reports fall behind.
- **Privacy and trust.** Mask customer details in AI requests and logs. Require desk login. Confirm STOP once, then block all contact. Close abuse politely. Never promise refunds, discounts or free delivery.

Sources — Dellivery client brief, kick-off transcript, v1.1 pilot data and official India AI Open problem statement. Targets are client goals. Pilot results are pending.
