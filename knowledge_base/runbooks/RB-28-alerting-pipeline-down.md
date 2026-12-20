---
doc_id: RB-28
title: AlertmanagerDeadMansSwitch (alerting pipeline down)
type: runbook
services: [alertmanager, prometheus]
team: platform
alerts: [AlertmanagerDeadMansSwitch]
related: [PM-12, RB-20, RB-23, RB-26]
last_reviewed: 2026-10-20
---
# AlertmanagerDeadMansSwitch (alerting pipeline down)

## Overview
This page means the alerting pipeline (Prometheus to Alertmanager to PagerDuty and Slack) has probably stopped. **While it is open, assume no other alert is being delivered.**

The check works like this. Prometheus has a rule called `Watchdog` that is always firing. Alertmanager sends it every minute to an external Healthchecks.io check named `bc-prod-alertmanager`. If Healthchecks.io gets no ping for more than 10 minutes, it opens a PagerDuty incident called `AlertmanagerDeadMansSwitch` directly, without going through Alertmanager.

Since INC-2026-044 (REL-390) that PagerDuty incident pages `platform-primary`. Before, the check only emailed a shared inbox, and the company was blind for 6 h 12 min.

## Alert
The page itself is not a Prometheus rule, so there is no PromQL to find. These are the pieces that feed it:
```yaml
# PrometheusRule (kube-prometheus-stack)
- alert: Watchdog
  expr: vector(1)
  labels: { severity: none }

# Alertmanager route
- matchers: ['alertname = "Watchdog"']
  receiver: healthchecks-deadmans
  group_wait: 0s
  group_interval: 1m
  repeat_interval: 1m
```
- The webhook URL comes from Secrets Manager `prod/platform/healthchecks-ping-url`.
- Healthchecks.io settings: period 1 minute, grace 10 minutes. Integration: PagerDuty, service `AlertmanagerDeadMansSwitch`, rotation `platform-primary`.
- `runbook_url`: `https://runbooks.bc.internal/RB-28`

## Impact
No pages and no Slack ticket alerts reach any team. A customer-facing incident can be in progress without anyone being notified.

## Diagnosis
1. Open the Healthchecks.io check `bc-prod-alertmanager` and note the time of the last ping. That is when the blind period started.
2. Check the Alertmanager pods (namespace `monitoring`):
   ```bash
   kubectl -n monitoring get pods -l app.kubernetes.io/name=alertmanager
   kubectl -n monitoring logs alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager --previous | tail -20
   ```
   `msg="Loading configuration file failed"` means a bad configuration. This is what happened in INC-2026-044.
3. Check whether Prometheus can reach Alertmanager. Run `kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090` and query:
   ```promql
   prometheus_notifications_alertmanagers_discovered
   rate(prometheus_notifications_errors_total[5m])
   ```
4. If Alertmanager is up, check whether the webhook to Healthchecks.io is failing, for example because of the egress proxy:
   ```promql
   rate(alertmanager_notifications_failed_total{integration="webhook"}[5m])
   ```
5. Look for a recent config change: `argocd app history kube-prometheus-stack-prod`.
6. Validate the live config:
   ```bash
   kubectl -n monitoring get secret alertmanager-kube-prometheus-stack-alertmanager-generated \
     -o jsonpath='{.data.alertmanager\.yaml\.gz}' | base64 -d | gunzip > am.yaml
   amtool check-config am.yaml
   ```

## Mitigation
1. **Tell people you are blind.** Post in `#incidents` that alerting is down, and ask each team's on-call to watch their main Grafana dashboards. If the pipeline is not restored within 15 minutes, declare a SEV2 (`/incident new`, RB-26).
2. **Bad config:** revert the commit in `brightcart/deploy-charts`, or run `argocd app set kube-prometheus-stack-prod --sync-policy none` and then `argocd app rollback kube-prometheus-stack-prod <history-id>` (RB-23).
3. **Always run `amtool check-config` before you apply any Alertmanager config, including a hotfix.** CI runs it since REL-391, but a manual apply skips CI. Also test routing:
   ```bash
   amtool config routes test --config.file=am.yaml severity=page team=checkout
   ```
4. **Pods Pending or OOMKilled:** see RB-20 or RB-19.
5. **After recovery**, list alerts that fired during the gap. Prometheus resends only the alerts that are still active.
   ```promql
   max_over_time(ALERTS{alertstate="firing", severity="page"}[6h])
   ```
   Confirm delivery end to end:
   ```bash
   kubectl -n monitoring port-forward svc/kube-prometheus-stack-alertmanager 9093 &
   amtool alert add rb28_test severity=ticket team=platform --alertmanager.url=http://localhost:9093
   ```
   Then check that the test alert appears in `#platform-alerts`.

## Escalation
- Owner: `platform-primary`. The page comes straight from Healthchecks.io through PagerDuty, and the standard escalation applies (secondary after 10 min).
- If a false positive is caused by a Healthchecks.io outage, confirm that Alertmanager is healthy, then acknowledge and note it in `#platform-alerts`.

## Related
- PM-12 INC-2026-044 (6 h 12 min without alerts)
- RB-20 KubePodPendingTooLong
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
