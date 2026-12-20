---
doc_id: PM-11
title: "INC-2026-040: about 61,000 duplicate SMS after TextBeam rate limiting and retries without backoff"
type: postmortem
incident_id: INC-2026-040
incident_date: 2026-09-25
severity: SEV3
duration_minutes: 130
services: [notification-worker]
team: delivery
alerts: [NotificationDeliveryFailureRateHigh]
related: [RB-11, RB-24, RB-09]
---
# INC-2026-040: about 61,000 duplicate SMS after TextBeam rate limiting and retries without backoff

## Summary
On Friday 2026-09-25, during the Fresh Friday peak, notification-worker sent about 61,000 duplicate "your courier is arriving" SMS. Outbound SMS volume passed TextBeam's limit of 50 messages per second and TextBeam started returning HTTP 429. notification-worker retried immediately and without an idempotency key, so messages that TextBeam had already delivered were sent again, and the extra retries pushed traffic even further over the limit.

The Delivery on-call stopped the duplicates by turning on the kill switch `ks.notifications.sms`, purged `notify.outbound.retry`, and deployed a fix with exponential backoff and an idempotency key. Orders and deliveries were not affected, so the incident was classified SEV3 and handled by the Delivery team without an IC.

## Impact
- About 61,000 duplicate SMS went to about 8,200 customers; some received 12 copies of the same text.
- About 3,900 "courier arriving" SMS were not sent while the kill switch was on (17:31 to 18:15). Emails were sent as normal.
- Customer Support handled about 640 contacts about the texts.

## Timeline (UTC)
- 16:12 - "SMS sent/s" passes 50 for the first time. TextBeam returns HTTP 429. Impact starts.
- 16:20 - Retries push send attempts to about 140/s. The HPA scales notification-worker from 4 to 10 pods on queue depth.
- 16:27 - NotificationDeliveryFailureRateHigh fires as a ticket in `#team-delivery`; nobody picks it up during the peak.
- 17:05 - Customer Support reports duplicate texts in `#cs-escalations`.
- 17:12 - CS lead pages `delivery-primary`. On-call acknowledges at 17:15 and opens `#inc-20260925-duplicate-sms` as SEV3.
- 17:24 - Worker logs show batches answered with 429 and then re-sent in full.
- 17:31 - `ks.notifications.sms` turned on in Unleash. Duplicate sends stop.
- 17:36 - `rabbitmqctl purge_queue notify.outbound.retry` removes about 37,000 messages.
- 17:50 - notification-worker 3.4.1 built with exponential backoff, an idempotency key and a 40 msg/s client-side limit.
- 18:05 - The on-duty IC from `incident-commanders` approves a freeze exception; 3.4.1 deployed with Argo CD.
- 18:15 - `ks.notifications.sms` turned off. "SMS sent/s" stays at or below 40.
- 18:22 - SMS failure ratio under 1%. Incident resolved.

## Root cause
notification-worker sent SMS through TextBeam's batch endpoint, up to 10 messages per request. When the account limit was reached in the middle of a batch, TextBeam delivered the messages that fit under the limit but answered the whole request with HTTP 429. The worker treated the full batch as failed and published every message in it to `notify.outbound.retry`. At the time that queue had a fixed 1-second TTL and dead-lettered straight back to `notify.outbound`, so a failed batch was retried about one second later, with no backoff and no limit on attempts. Because requests carried no idempotency key, TextBeam treated every retry as a new message and sent it again.

This created a feedback loop: each retry added traffic on top of peak volume, causing more 429 responses and more retries. The HPA made it worse: it scaled notification-worker on queue depth, and the growing retry traffic made the queue look busy, so more pods sent more requests into the same 50 messages/second account limit. The worker had no client-side rate limit; it had never reached the TextBeam limit before.

## Detection
The ticket alert fired 15 minutes after impact started, as designed, but nobody watched `#team-delivery` during the peak. Customer Support paged the on-call 45 minutes later.

## Resolution and recovery
The kill switch was the fastest way to stop harm: it paused all outbound SMS while email continued. Purging the retry queue cleared the loop. Release 3.4.1 retries with exponential backoff, sends an `Idempotency-Key` header of `<order_id>:<template>` on every request, and limits SMS to 40 messages/second.

## What went well
- `ks.notifications.sms` stopped duplicates within seconds and kept email working.
- The fix was built and deployed within an hour.

## What went poorly
- A provider's 429 caused us to resend messages it had already delivered.
- Retries had no backoff, no attempt limit and no idempotency key.
- A ticket alert during the peak went unseen for an hour.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-377 | Exponential backoff for notification retries (2 s doubling to 5 min, max 6 attempts) and a 40 msg/s client-side SMS limit | Delivery | 2026-10-09 | Done |
| REL-378 | Send an `Idempotency-Key` on every TextBeam request and track suppressed duplicates | Delivery | 2026-10-09 | Done |

## Lessons learned
Retrying is only safe when the retried operation is idempotent and the retries slow down. Here neither was true, so a rate limit that should have caused a short delay instead turned into tens of thousands of extra messages and a load spike that fed itself. We also learned that "failed" from a provider does not always mean "nothing happened", and that a ticket alert is easy to miss on the busiest evening of the week. Rate limits from external providers belong in our own client, well below the provider's number, so that we never depend on the provider to push back.
