---
doc_id: RB-30
title: Rotating secrets, API keys and JWT signing keys
type: runbook
services: [auth-service, edge-gateway, payments-api, inventory-sync, orders-api]
team: platform
alerts: []
related: [RB-05, RB-22, RB-14, RB-07, PM-02, PM-08, PM-14]
last_reviewed: 2026-11-25
---
# Rotating secrets, API keys and JWT signing keys

## Overview
Production secrets live in AWS Secrets Manager (`eu-central-1`). External Secrets Operator syncs them into Kubernetes every hour. After changing a secret, force the sync instead of waiting:
```bash
kubectl -n <namespace> annotate externalsecret <name> force-sync=$(date +%s) --overwrite
```
Most services read secrets at startup, so a rolling restart follows the sync. Never rotate during the Fresh Friday freeze (Fridays 14:00-20:00 UTC).

## When to use
| Secret | Secrets Manager path | ExternalSecret (namespace) | Cadence | Owner |
|---|---|---|---|---|
| JWT signing keys | `prod/auth/jwt-signing-keys` | `auth-jwt-signing-keys` (identity) | every 90 days | Identity |
| OrbitPay API key | `prod/payments/orbitpay-api-key` | `orbitpay-api-key` (payments) | quarterly; keys expire 90 days after creation | Payments |
| StockPilot token | `prod/catalog/stockpilot-token` | `stockpilot-token` (catalog) | token expires every 180 days | Discovery |
| DB credentials | `prod/payments/payments-db-app`, `prod/orders/orders-db-app` | `payments-db-app`, `orders-db-app` | every 90 days | owning team + `data-primary` |

## Impact
Rotations done in the wrong order break production. In INC-2026-052 a JWT key activated too early logged customers out. In INC-2026-007 the OrbitPay key had silently expired and delayed a PSP failover by 23 minutes.

## Diagnosis
List when each secret last changed:
```bash
aws secretsmanager list-secrets --region eu-central-1 --filters Key=name,Values=prod/ \
  --query 'SecretList[].[Name,LastChangedDate]' --output table
```
After a sync, `kubectl -n <namespace> get externalsecret <name>` must show `SecretSynced`.

## Mitigation
### JWT signing keys (two-phase, since INC-2026-052)
edge-gateway caches the JWKS for 6 hours, so a new key must be **published at least 24 hours before it is activated**. The secret holds `active_kid` and a `keys` list (`kid`, private key, `published_at`); kids are named `bc-<yyyy>-<mm>`.
1. **Publish.** Add the new RS256 key to `keys` without changing `active_kid`. Force-sync `auth-jwt-signing-keys` and run `kubectl -n identity rollout restart deploy/auth-service`. Check that both kids are listed: `curl -s https://api.brightcart.example/.well-known/jwks.json | jq -r '.keys[].kid'`.
2. **Wait at least 24 hours.**
3. **Activate.** Set `active_kid` to the new kid, force-sync, restart auth-service. auth-service refuses a kid published less than 24 hours ago (REL-416). Watch AuthLoginFailureSpike and "Edge JWT rejections" for 30 minutes (RB-22).
4. **Retire.** Remove the old key no earlier than 24 hours after activation. Until then, rollback is simply setting `active_kid` back.

### OrbitPay API key (quarterly)
OrbitPay only carries traffic during a failover, so an expired key stays invisible until you need it.
1. Create a new key in the OrbitPay dashboard (`dashboard.orbitpay.example`); two keys can be active at once.
2. `aws secretsmanager put-secret-value --secret-id prod/payments/orbitpay-api-key --secret-string file://orbitpay-key.txt`, then delete the local file.
3. Force-sync `orbitpay-api-key` in `payments`, then `kubectl -n payments rollout restart deploy/payments-api`.
4. Verify: `payments_synthetic_auth_success{psp="orbitpay"}` is 1 on the next run (every 5 minutes, REL-233) and the RB-05 pre-flight call returns `200`.
5. Revoke the old key in the dashboard after 24 hours.

### StockPilot token (180 days)
A ticket alert fires 14 days before expiry (REL-332).
1. Create a new token in the StockPilot partner portal and store it in `prod/catalog/stockpilot-token`.
2. Force-sync `stockpilot-token` in `catalog`. No restart: the CronJob starts a new pod every run.
3. Verify the next run updated items (`inventory_sync_items_updated > 0`). An expired token returns HTTP 401 (INC-2026-029, RB-14).

### Database credentials (90 days)
Each database has two app roles that alternate (`payments_app_a` / `payments_app_b`, same pattern for orders), so live connections never break.
1. In `psql` on the primary, set a new password on the **inactive** role with `\password payments_app_b`.
2. Point `prod/payments/payments-db-app` at that role and password; force-sync `payments-db-app`.
3. Run `RELOAD;` on the `pgbouncer-payments` admin console (RB-07), then `kubectl -n payments rollout restart deploy/payments-api`.
4. Confirm `SHOW POOLS;` shows the new role and that the old role's connections drain.

## Escalation
- JWT problems: `identity-primary`. OrbitPay: `payments-primary`. DB credentials: `data-primary`.
- External Secrets Operator not syncing: `platform-primary`.

## Related
- RB-05 PSP failover, RB-22 AuthLoginFailureSpike, RB-14 InventorySyncJobFailed, RB-07 PgBouncerClientWaitHigh
- PM-02 (INC-2026-007), PM-08 (INC-2026-029), PM-14 (INC-2026-052)
