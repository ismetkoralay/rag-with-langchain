---
doc_id: RB-21
title: RedisMemoryHigh
type: runbook
services: [session-cache, checkout-api, auth-service]
team: data
alerts: [RedisMemoryHigh]
related: [PM-07, RB-22, RB-23, RB-26]
last_reviewed: 2026-07-14
---
# RedisMemoryHigh

## Overview
`session-cache` is an ElastiCache Redis 7 replication group on node type `cache.r7g.xlarge` (26.32 GiB; it was `cache.r7g.large` with 13.07 GiB until INC-2026-025). It holds three kinds of data:
- shopping carts from `checkout-api` (keys `cart:<cart_id>`, TTL 48h, refreshed on every cart write)
- sessions from `auth-service` (keys `sess:<session_id>`)
- refresh tokens from `auth-service` (keys `rt:<token_id>`)

Carts and sessions share one memory budget until REL-318 (separate caches) is done.

## Alert
```promql
# page: memory nearly full
redis_memory_used_bytes{replication_group="session-cache"} / redis_memory_max_bytes{replication_group="session-cache"} > 0.90   # for: 10m
# ticket: early warning, added by REL-319 after INC-2026-025
redis_memory_used_bytes{replication_group="session-cache"} / redis_memory_max_bytes{replication_group="session-cache"} > 0.80   # for: 30m
# page: evictions happening
rate(redis_evicted_keys_total{replication_group="session-cache"}[5m]) > 100                                                      # for: 2m
```
- `severity=page` goes to PagerDuty `data-primary`. `severity=ticket` goes to `#data-alerts`.
- `runbook_url`: `https://runbooks.bc.internal/RB-21`

## Impact
The `maxmemory-policy` is **`volatile-lru`**. When memory is full, Redis evicts only keys that have a TTL, and among those it picks the least recently used. Every cart, session and refresh token has a TTL, so all of them can be evicted.

Under load the victims are mostly refresh tokens. An `rt:` key is read only when a client refreshes its access token. For a user who has not opened the app for hours, that key is the least recently used one in the cache, while carts are touched constantly. When the user returns, the refresh fails and they are logged out. In INC-2026-025 this logged out about 210,000 users.

If no evictable keys remain, writes fail with `OOM command not allowed when used memory > 'maxmemory'` and cart updates in checkout start failing.

## Diagnosis
1. Grafana **"Redis / session-cache"**: check the panels **"Memory used / maxmemory"**, **"Evicted keys/s"** and **"Keys by prefix"**. A memory ramp that started days ago points to a TTL change, not to traffic.
2. Check the policy and the eviction counters from a debug pod:
   ```bash
   kubectl -n checkout run redis-debug --rm -it --image=redis:7 -- bash
   redis-cli -h session-cache.bc.internal -p 6379 --tls INFO memory | grep -E 'used_memory_human|maxmemory_human|maxmemory_policy|mem_fragmentation_ratio'
   redis-cli -h session-cache.bc.internal -p 6379 --tls INFO stats | grep -E 'evicted_keys|expired_keys'
   redis-cli -h session-cache.bc.internal -p 6379 --tls INFO keyspace
   ```
   In `INFO keyspace`, `keys` far above `expires` means keys without a TTL are taking memory, and Redis can never evict them.
3. Find out which prefix grew. Sample sizes and TTLs:
   ```bash
   redis-cli -h session-cache.bc.internal -p 6379 --tls --memkeys -i 0.1 | tail -20
   redis-cli -h session-cache.bc.internal -p 6379 --tls TTL cart:<cart_id>
   ```
   Never run `KEYS *` on this cluster.
4. Look for recent TTL or payload changes: `argocd app history checkout-api-prod` and `argocd app history auth-service-prod`.
5. Measure user impact in Loki: `{namespace="identity", app="auth-service"} |= "refresh token not found"`. In RB-22 the same failures show up as login failure reason `refresh_token_not_found`.

## Mitigation
1. **Ticket at 80%:** plan a scale-up or a cleanup during business hours. Do not do it during the Fresh Friday freeze (Fridays 14:00-20:00 UTC).
2. **A recent change grew the keys** (longer TTL, bigger cart payload): roll it back (RB-23). This only helps new writes. Existing keys keep their old TTL until they are next written.
3. **Scale up the node type.** This works online and took about 18 minutes in INC-2026-025:
   ```bash
   aws elasticache modify-replication-group --replication-group-id session-cache --cache-node-type cache.r7g.2xlarge --apply-immediately
   ```
   During the freeze this needs IC approval.
4. **Do not** run `FLUSHALL` or `FLUSHDB`, because that logs everyone out. Do not switch the policy to `allkeys-lru` or `noeviction`. The first can evict keys that have no TTL. The second makes cart writes fail.

## Escalation
- Owner: `data-primary`.
- Evictions of `rt:` keys: bring in `identity-primary`. Cart TTL or payload changes: bring in `checkout-primary`.
- If users are being logged out at scale, declare a SEV2 with `/incident new` (RB-26).

## Related
- PM-07 INC-2026-025 (session-cache hit maxmemory, refresh tokens evicted)
- RB-22 AuthLoginFailureSpike
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
