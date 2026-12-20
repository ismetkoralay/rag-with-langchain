---
doc_id: PM-12
title: "INC-2026-044: Six hours without alerts after an invalid Alertmanager route matcher"
type: postmortem
incident_id: INC-2026-044
incident_date: 2026-10-08
severity: SEV2
duration_minutes: 372
services: [alertmanager, prometheus]
team: platform
alerts: [AlertmanagerDeadMansSwitch]
related: [RB-28, RB-26, RB-23, RB-13]
---
# INC-2026-044: Six hours without alerts after an invalid Alertmanager route matcher

## Summary
On Thursday 2026-10-08, Brightcart had no working alerting for 6 hours 12 minutes, from 10:49 to 17:01 UTC. A pull request added an Alertmanager route with a regular-expression matcher that was missing a closing parenthesis. The same PR bumped the kube-prometheus-stack chart, which restarted both Alertmanager replicas. Both failed to load the invalid configuration and went into CrashLoopBackOff, so no page or Slack alert reached any team.

The dead-man's switch noticed within ten minutes. The Healthchecks.io check `bc-prod-alertmanager` stopped receiving the `Watchdog` heartbeat, but its only integration was an email to a shared inbox that nobody watched. The outage was finally noticed by an engineer who found an alert channel suspiciously quiet.

## Impact
- No alerts were delivered for 372 minutes. During that window, 31 alerts were firing, 4 of them `severity=page`.
- SearchLatencyHigh was true from 13:05 to 13:24 (catalog-search-api p95 about 1.1 s) and nobody was paged.
- No customer-facing incident is known to have been missed. That was luck, not design.

## Timeline (UTC)
- 10:31 - A PR to `brightcart/deploy-charts` is merged. It adds a route for Delivery ticket alerts with the matcher `service =~ "(notification-worker|courier-dispatch"`, and it bumps the chart version.
- 10:47 - Argo CD syncs `kube-prometheus-stack-prod`. The hot reload fails (`Loading configuration file failed`), and Alertmanager keeps running with the old config.
- 10:49 - The chart bump restarts both replicas. They fail with `error parsing regexp: missing closing )` and enter CrashLoopBackOff. **Blind window starts.**
- 10:59 - Healthchecks.io marks `bc-prod-alertmanager` down and emails the shared SRE inbox.
- 11:05 - Argo CD marks the app Degraded. No notification is configured for this.
- 16:52 - A Payments engineer notices that `#payments-alerts` has been silent since late morning. `alertmanager.bc.internal` returns 503, and the engineer pages `platform-primary` manually.
- 16:55 - Platform reads the regexp error in the `--previous` container logs.
- 16:58 - SEV2 declared; channel `#inc-20261008-alertmanager-down`. Platform runs `argocd app set kube-prometheus-stack-prod --sync-policy none`, then `argocd app rollback`.
- 17:01 - Both replicas are Running and the Watchdog ping resumes. **Blind window ends.**
- 17:45 - The Delivery route is re-applied with a fixed regex, after `amtool check-config` passes.

## Root cause
The trigger was a one-character typo in a route matcher. The deeper cause was that nothing between the editor and production validated Alertmanager configuration. The config is embedded as plain YAML in the kube-prometheus-stack values: Helm renders it, Argo CD applies it, and the operator stores it without checking matcher syntax. The first component to parse the regular expression was Alertmanager itself. A failed hot reload alone would have been harmless, because Alertmanager keeps its last good config. But the chart bump in the same PR forced a cold start, and on a cold start there is no last good config.

We stayed blind because every signal went through the broken component, or went nowhere. `AlertmanagerFailedReload` fired at 10:47, but only Alertmanager can deliver it. The Argo CD Degraded state had no notification. The one independent signal, the Healthchecks.io check, did its job at 10:59. Its output went to an unowned inbox that gets dozens of automated emails a day. A dead-man's switch that does not page is a log entry, not an alert.

## Detection
Detection took 6 hours 3 minutes, and it came from a human noticing an absence, not from any alert.

## Resolution and recovery
Rolling back the Argo CD app restored the previous config within three minutes. Prometheus re-sent alerts that were still active. Alerts that fired and resolved inside the window were reviewed by hand from the `ALERTS` series.

## What went well
- The cause was found in three minutes from the container logs.
- The dead-man's switch design was sound; only its target was wrong.

## What went poorly
- There was no CI validation for the config that controls all paging.
- A risky route change and a chart upgrade were shipped in one PR.
- The dead-man's switch only emailed a shared inbox.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-390 | Healthchecks.io check `bc-prod-alertmanager` pages `platform-primary` via PagerDuty (service `AlertmanagerDeadMansSwitch`) instead of emailing the shared inbox | Platform | 2026-10-15 | Done |
| REL-391 | GitHub Actions runs `amtool check-config` on the rendered Alertmanager config for every PR to `brightcart/deploy-charts` | Platform | 2026-10-22 | Done |

## Lessons learned
The alerting pipeline is the one system whose failure cannot be reported through itself. Its health signal must take a fully independent path to a human, and that path must end in a page, not an inbox. We had built the independent check and then given it the weakest possible notification channel, which left us as blind as having no check at all. We also learned to validate configuration where it is written, not where it is loaded: a regex typo should fail a pull request in seconds. RB-28 now tells on-call engineers to run `amtool check-config` before applying any Alertmanager config, including hotfixes that bypass CI.
