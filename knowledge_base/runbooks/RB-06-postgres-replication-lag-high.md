---
doc_id: RB-06
title: PostgresReplicationLagHigh
type: runbook
services: [payments-api]
team: data
alerts: [PostgresReplicationLagHigh]
related: [RB-07, RB-26, PM-05]
last_reviewed: 2026-05-26
---
# PostgresReplicationLagHigh

## Overview
`payments-db` (RDS PostgreSQL 16, Multi-AZ) has a read replica, `payments-db-ro`, that serves order-status reads from payments-api ("is this order paid?"). When the replica falls behind, customers who already paid see "payment pending". Since INC-2026-018, finance exports run on a separate replica, `payments-db-analytics`. It is not covered by this alert and must never serve customer reads.

## Alert
```promql
max(pg_replication_lag_seconds{server="payments-db-ro"}) > 30
```
- `for: 5m`, label `severity=page`, routed to PagerDuty `data-primary`; `payments-primary` is added as a responder.
- `runbook_url`: `https://runbooks.bc.internal/RB-06`

## Impact
- Lag above 30 seconds: recently paid orders may show "payment pending".
- Lag of several minutes: customer contacts rise and some customers try to pay again. In INC-2026-018 lag reached 14 minutes and caused about 1,950 contacts.
- Card authorisations and other writes are not affected; they use the primary.

## Diagnosis
Connect from the bastion: `psql "host=payments-db-ro.bc.internal dbname=payments user=oncall_dba"`.

1. Open Grafana dashboard **Postgres / Replication**: panels "Replay lag", "WAL received vs replayed" and "Standby conflicts".
2. On the replica, check whether WAL arrives but is not replayed:
   ```sql
   SELECT now() - pg_last_xact_replay_timestamp() AS replay_delay,
          pg_last_wal_receive_lsn() AS received,
          pg_last_wal_replay_lsn()  AS replayed,
          pg_is_wal_replay_paused() AS paused;
   ```
   `received` moving while `replayed` is stuck means replay is blocked on the replica (step 3). Both stuck means WAL is not arriving (step 5).
3. Find long-running queries **on the replica**, not the primary. In INC-2026-018 the first responder checked the primary and lost several minutes.
   ```sql
   SELECT pid, usename, application_name, now() - xact_start AS xact_age,
          state, left(query, 80) AS query
   FROM pg_stat_activity
   WHERE backend_type = 'client backend' AND xact_start IS NOT NULL
   ORDER BY xact_age DESC LIMIT 10;
   ```
4. Check the conflict setting:
   ```sql
   SHOW max_standby_streaming_delay;   -- expected: 30s
   SELECT * FROM pg_stat_database_conflicts WHERE datname = 'payments';
   ```
   A value of `-1` means the parameter group `payments-db-ro-pg16` has drifted and a query can block replay forever.
5. If WAL is not arriving, check the primary:
   ```sql
   SELECT application_name, client_addr, state, sent_lsn, replay_lsn,
          write_lag, flush_lag, replay_lag
   FROM pg_stat_replication;
   ```
   Also check CloudWatch `ReplicaLag` and `WriteIOPS` for a write burst (bulk update, large migration).

## Mitigation
1. **Cancel the blocking query**: `SELECT pg_cancel_backend(<pid>);`. If it is still running after 30 seconds, use `SELECT pg_terminate_backend(<pid>);`. Replay normally catches up within a few minutes.
2. **Stop it from coming back.** Finance and ad-hoc reports belong on `payments-db-analytics`. Ask the owner to disable automatic retries; in INC-2026-018 the `finance-recon` export retried and blocked replay a second time.
3. **Fix the parameter** if it is not 30s. It is dynamic, so no reboot is needed:
   ```bash
   aws rds modify-db-parameter-group --db-parameter-group-name payments-db-ro-pg16 \
     --parameters "ParameterName=max_standby_streaming_delay,ParameterValue=30000,ApplyMethod=immediate"
   ```
4. **Write burst on the primary**: pause the batch job causing it and let the replica catch up.
5. If lag stays above 5 minutes with no clear cause, declare SEV2 and escalate.

## Escalation
- `data-primary` owns the replica; `payments-primary` handles customer-facing impact.
- Lag above 5 minutes with customer contacts: SEV2 via `/incident new`, status page within 30 minutes, and tell Customer Support in `#incidents`.
- Replica unhealthy in RDS: open an AWS Support case ("production system impaired").

## Related
- RB-07 PgBouncerClientWaitHigh
- RB-26 Incident response and severity levels
- PM-05 (INC-2026-018)
