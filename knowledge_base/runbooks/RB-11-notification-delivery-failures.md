---
doc_id: RB-11
title: NotificationDeliveryFailureRateHigh
type: runbook
services: [notification-worker]
team: delivery
alerts: [NotificationDeliveryFailureRateHigh]
related: [RB-24, RB-09, RB-30, PM-11]
last_reviewed: 2026-10-09
---
# NotificationDeliveryFailureRateHigh

## Overview
notification-worker (Node.js, namespace `delivery`) consumes `notify.outbound` and sends SMS through TextBeam and email through Amazon SES. Failed sends go to `notify.outbound.retry`. Since INC-2026-040 retries use exponential backoff (2 s doubling to 5 min, 6 attempts) and every TextBeam request carries an `Idempotency-Key` of `<order_id>:<template>`, so a retried SMS is not delivered twice. A client-side limiter, env `NOTIFY_SMS_MAX_RPS` (default 40), keeps the worker below the TextBeam account limit of 50 messages/second. TextBeam returns HTTP 429 above that limit.

## Alert
```promql
sum by (channel) (rate(notification_delivery_total{status="failed"}[15m]))
/
sum by (channel) (rate(notification_delivery_total[15m])) > 0.10
```
SMS or email failure ratio above 10% `for: 15m`. Label `severity=ticket`, so it posts to Slack `#team-delivery` and does not page.

## Impact
Customers miss order confirmations and "your courier is arriving" messages. Orders and deliveries are not affected. The worse case is duplicates: in INC-2026-040 retries without backoff sent about 61,000 duplicate SMS.

## Diagnosis
1. Open Grafana dashboard "Delivery / Notifications" (panels "Failure ratio by channel", "Provider responses by status code", "SMS sent/s", "Retry queue depth", "Duplicates suppressed").
2. Find the failing channel and status code in the logs:
   ```bash
   kubectl -n delivery logs deploy/notification-worker --since=30m | grep '"provider":"textbeam"' | grep -oE '"status":[0-9]+' | sort | uniq -c
   ```
3. SMS, by status code:
   - `429`: rate limit. Check that "SMS sent/s" stays under 50 and that `NOTIFY_SMS_MAX_RPS` was not raised.
   - `401`: bad or rotated API key. The key is in Secrets Manager `prod/delivery/textbeam-api-key` (ExternalSecret `textbeam-api-key`).
   - `5xx` or timeouts: check `status.textbeam.example`.
4. Email: look for `Throttling` or `MessageRejected` from SES and check the account quota:
   ```bash
   aws sesv2 get-account --region eu-central-1 --query SendQuota
   ```
5. Check the retry queue. A fast-growing `notify.outbound.retry` means sends are failing in a loop:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmqctl list_queues name messages_ready | grep notify
   ```
6. Check Customer Support reports in `#cs-escalations` for duplicate texts.

## Mitigation
1. **429 from TextBeam**: lower `NOTIFY_SMS_MAX_RPS` in the chart values and sync. Do not scale notification-worker up; all pods share the 50 messages/second account limit, so more pods make it worse.
2. **401 from TextBeam**: rotate the key (RB-30), then force the sync:
   ```bash
   kubectl -n delivery annotate externalsecret textbeam-api-key force-sync=$(date +%s) --overwrite
   kubectl -n delivery rollout restart deployment/notification-worker
   ```
3. **Customers receive duplicates, or SMS failures keep growing**: turn on kill switch `ks.notifications.sms` in Unleash (`flags.bc.internal`, see RB-24). It pauses all outbound SMS while email continues. SMS jobs consumed while the switch is on are acknowledged and logged as `sms_suppressed reason=killswitch`; they are not sent later.
4. **Retry loop**: once the switch is on, purge only the retry queue:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmqctl purge_queue notify.outbound.retry
   ```
   Never purge `notify.outbound`; it holds first-attempt messages.
5. **SES throttling**: lower `NOTIFY_EMAIL_MAX_RPS` and open a quota request with AWS.

Turn `ks.notifications.sms` off once "SMS sent/s" is stable under 50 and the failure ratio is below 10%.

## Escalation
- This is a ticket alert for `delivery-primary` during business hours.
- If customers receive duplicate SMS, page `delivery-primary` and treat it as SEV3 (as in INC-2026-040).
- TextBeam support: vendor portal, account "brightcart-prod".

## Related
- RB-24 Using kill switches (Unleash)
- RB-09 RabbitMQQueueBacklogHigh
- RB-30 Rotating secrets, API keys and JWT signing keys
- PM-11 INC-2026-040
