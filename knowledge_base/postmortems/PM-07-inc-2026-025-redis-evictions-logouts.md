---
doc_id: PM-07
title: "INC-2026-025: Users logged out after session-cache hit maxmemory and evicted refresh tokens"
type: postmortem
incident_id: INC-2026-025
incident_date: 2026-06-26
severity: SEV2
duration_minutes: 41
services: [session-cache, checkout-api, auth-service]
team: data
alerts: [RedisMemoryHigh]
related: [RB-21, RB-22, RB-23, RB-26]
---
# INC-2026-025: Users logged out after session-cache hit maxmemory and evicted refresh tokens

## Summary
On Friday 2026-06-26, during the Fresh Friday sale, the Redis cluster `session-cache` reached `maxmemory` at 16:14 UTC and began evicting keys. The cluster runs `maxmemory-policy volatile-lru`. The keys it evicted were mostly refresh tokens of users who were not active at that moment. When those users came back, their session could not be refreshed and they were logged out. About 210,000 users had to log in again.

Memory had been growing for three days, since checkout-api release 3.27.0 changed the cart TTL from 2 hours to 7 days. We mitigated by scaling from `cache.r7g.large` to `cache.r7g.xlarge` and setting the cart TTL to 48 hours. The incident lasted 41 minutes.

## Impact
- About 210,000 users were forced to log in again, and Customer Support received about 1,400 contacts about it.
- About 1.2 million keys were evicted, mostly `rt:` (refresh token) keys. Carts in active use were not affected.
- No orders or payments were lost.

## Timeline (UTC)
- 2026-06-23 10:42 - checkout-api 3.27.0 deployed. `CART_TTL` in ConfigMap `checkout-api-config` changes from `2h` to `168h` for a cart-recovery email experiment.
- 2026-06-23 to 06-26 - `session-cache` memory grows from 58% to 87% of maxmemory. No alert exists below 90%.
- 16:00 - Fresh Friday starts and cart writes roughly triple.
- 16:14 - Used memory reaches maxmemory. Evictions begin, peaking at about 2,300 keys/s.
- 16:16 - RedisMemoryHigh (evictions > 100/s) pages `data-primary`.
- 16:22 - Customer Support reports a surge of "I was logged out" contacts in `#incidents`.
- 16:24 - SEV2 declared; channel `#inc-20260626-session-logouts`.
- 16:30 - `redis-cli --memkeys` shows `cart:` keys using 71% of memory, with TTLs of up to 7 days. Checkout links this to 3.27.0.
- 16:33 - The IC approves two exceptions to the Fresh Friday freeze.
- 16:34 - `aws elasticache modify-replication-group --cache-node-type cache.r7g.xlarge --apply-immediately` starts.
- 16:41 - `CART_TTL=48h` is synced to `checkout-api-prod`.
- 16:52 - The scale-up completes. Memory drops to 46% and evictions stop.
- 16:55 - The refresh failure rate is back to baseline. Incident mitigated.

## Root cause
The trigger was the cart TTL change in checkout-api 3.27.0. The Checkout team reviewed it as a configuration-only change. Nobody on the review knew that carts share a Redis cluster, and its memory budget, with auth-service sessions and refresh tokens. With a 7-day TTL, abandoned carts that used to expire the same afternoon accumulated for a week. Within three days they took up more than two thirds of the cache.

The eviction policy decided who got hurt. Under `volatile-lru`, Redis evicts only keys that have a TTL, choosing approximately the least recently used ones. Carts, sessions and refresh tokens all carry TTLs, so all were candidates. During the sale, carts were read and written constantly, while a refresh token is touched only when its owner's client refreshes an access token. The refresh tokens of everyone not shopping at that moment were therefore the oldest keys in the cache, and they were evicted first. Nothing failed visibly at eviction time. The logouts appeared later, as each affected user returned and found no token.

## Detection
The eviction condition of RedisMemoryHigh paged two minutes after evictions started. The three-day growth from 58% to 87% was invisible, because the only memory threshold was the 90% page.

## Resolution and recovery
The online scale-up to `cache.r7g.xlarge` (13.07 GiB to 26.32 GiB per node) took 18 minutes, with no failover errors. The new `CART_TTL` of `48h` applies only to newly written carts, so the old 7-day carts expired gradually over the following week. Evicted refresh tokens could not be restored.

## What went well
- The eviction alert paged within two minutes.
- The IC approved the freeze exceptions three minutes after the cause was found.

## What went poorly
- Nobody treated the TTL change as a capacity change.
- There was no early-warning memory alert.
- The first minutes of the response went to debugging auth-service.
- RB-21 did not explain `volatile-lru`.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-318 | Separate caches for carts (checkout-api) and sessions/refresh tokens (auth-service) | Data team with Checkout and Identity | 2026-12-31 | In progress |
| REL-319 | Add a RedisMemoryHigh ticket alert at 80% memory (`#data-alerts`) | Data team | 2026-07-03 | Done |

## Lessons learned
A shared cache turns every tenant's capacity decision into a decision for all tenants. Here a checkout product experiment logged out 210,000 users who were not even shopping. Eviction policy is part of the system's behaviour, not a storage detail. With `volatile-lru`, the data that is read least often goes first, and for us that was the data most expensive to lose. Until REL-318 separates the workloads, any TTL or payload change on `session-cache` is reviewed as a capacity change. Memory should also be alerted on its trend, not only near the cliff edge.
