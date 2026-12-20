---
doc_id: RB-22
title: AuthLoginFailureSpike
type: runbook
services: [auth-service, edge-gateway]
team: identity
alerts: [AuthLoginFailureSpike]
related: [RB-30, RB-21, RB-16, RB-23, PM-14]
last_reviewed: 2026-11-25
---
# AuthLoginFailureSpike

## Overview
auth-service (namespace `identity`) handles logins and token refreshes. It issues RS256 JWTs signed with the key whose `kid` is marked active in Secrets Manager `prod/auth/jwt-signing-keys`, and publishes the public keys at `https://api.brightcart.example/.well-known/jwks.json`. edge-gateway validates every JWT and caches the JWKS for 6 hours. Sessions and refresh tokens live in Redis `session-cache`.

Wrong passwords are normal and are excluded (`reason="invalid_credentials"`). This alert means customers cannot log in for a reason they cannot fix themselves.

## Alert
```promql
auth:login_failure_ratio:rate5m > 0.15

# recording rule
(
  sum(rate(auth_login_attempts_total{outcome="failure", reason!="invalid_credentials"}[5m]))
  + sum(rate(envoy_http_jwt_authn_denied{envoy_http_conn_manager_prefix="auth"}[5m]))
)
/
(
  sum(rate(auth_login_attempts_total[5m]))
  + sum(rate(envoy_http_jwt_authn_denied{envoy_http_conn_manager_prefix="auth"}[5m]))
)
```
- `for: 5m`, label `severity=page`, routed to PagerDuty `identity-primary`.
- Login and refresh requests carry the shopper's guest-cart JWT, so edge-gateway can reject them before auth-service sees them; those rejections are added from Envoy stats.
- `runbook_url`: `https://runbooks.bc.internal/RB-22`

## Impact
Customers are logged out or cannot log in, so they cannot check out. Widespread failures are at least SEV2 (RB-26).

## Diagnosis
1. Open Grafana dashboard **Identity / Auth Service**: panels "Login failures by reason", "Edge JWT rejections" and "Active kid".
   ```promql
   sum by (reason) (rate(auth_login_attempts_total{outcome="failure"}[5m]))
   ```
2. Classify:

| Signal | Likely cause | Next step |
|---|---|---|
| Edge JWT rejections high; edge logs `Jwks doesn't have key to match kid or alg from Jwt` | signing key activated before edge-gateway refreshed its JWKS | Mitigation 1 |
| `reason="session_store_error"` or `refresh_token_not_found` | Redis `session-cache` full, unreachable or evicting refresh tokens (INC-2026-025) | RB-21 |
| `reason="internal_error"` right after a release | auth-service bug | RB-23 |
| `reason="account_locked"` or `rate_limited` from few IPs | credential stuffing | Declare an incident (RB-26) |

3. Compare the published kids with the active kid:
   ```bash
   curl -s https://api.brightcart.example/.well-known/jwks.json | jq -r '.keys[].kid'
   aws secretsmanager get-secret-value --secret-id prod/auth/jwt-signing-keys \
     --query SecretString --output text | jq -r '.active_kid, (.keys[] | "\(.kid) \(.published_at)")'
   ```
   If the active kid was published less than 24 hours ago, this is a repeat of INC-2026-052.
4. Edge logs in Loki: `{namespace="edge", app="edge-gateway"} |= "jwt_authn"`.
5. Recent releases: `argocd app history auth-service-prod`.

## Mitigation
1. **Key activated too early.** Set `active_kid` in `prod/auth/jwt-signing-keys` back to the previous kid, keeping the new key in `keys`. Then sync and restart:
   ```bash
   kubectl -n identity annotate externalsecret auth-jwt-signing-keys force-sync=$(date +%s) --overwrite
   kubectl -n identity rollout restart deploy/auth-service
   ```
   Tokens already signed with the new kid keep failing until edge-gateway reloads the JWKS, so restart it too (rolling, safe behind the NLB):
   ```bash
   kubectl -n edge rollout restart deploy/edge-gateway
   kubectl -n edge rollout status deploy/edge-gateway
   ```
   Activate the new key again no earlier than 24 hours after it was published, following the two-phase rotation in RB-30.
2. **Session store errors**: follow RB-21.
3. **Bad auth-service release**: roll back with RB-23.
4. **Credential stuffing**: declare an incident; a suspected account takeover is a security breach and therefore SEV1.

## Escalation
- `identity-primary` first. Restarting edge-gateway is a `platform-primary` action; page them if you are not sure.
- Team coordination: `#team-identity`.

## Related
- RB-30 Rotating secrets, API keys and JWT signing keys
- RB-21 RedisMemoryHigh
- RB-16 EdgeGateway5xxSpike (note: JWT rejections are 401s and do not trigger it)
- RB-23 Rolling back a deployment with Argo CD
- PM-14 (INC-2026-052)
