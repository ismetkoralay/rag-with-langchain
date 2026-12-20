---
doc_id: PM-15
title: "INC-2026-055: Checkout latency caused by slow catalog search"
type: postmortem
incident_id: INC-2026-055
incident_date: 2026-12-04
severity: SEV2
duration_minutes: 44
services: [checkout-api, catalog-search-api]
team: checkout
alerts: [SearchLatencyHigh, CheckoutApiLatencyHigh]
related: [RB-03, RB-13, RB-24]
---
# INC-2026-055: Checkout latency caused by slow catalog search

## Summary
On Friday 2026-12-04, during the Fresh Friday peak, catalog search slowed down to a p95 of 2.4 s and dragged checkout down with it: checkout-api p95 reached 1.9 s against a 400 ms target. The incident lasted 44 minutes, from 16:07 to 16:51 UTC.

catalog-search-api release 3.14.0, deployed that morning, added `fuzziness: AUTO` to its `multi_match` query on three fields: `name`, `brand` and `category_path`. The query was fine at morning traffic but saturated OpenSearch at peak. Because checkout-api calls catalog-search-api synchronously for the "you might have forgotten" recommendations widget, checkout became slow as well. Enabling the kill switch `ks.checkout.recommendations` brought checkout p95 back to 310 ms, and then `ks.search.fuzzy` restored search.

## Impact
- Search p95 peaked at 2.4 s (normal is about 180 ms) between 16:07 and 16:51; about 3% of search requests timed out.
- checkout-api p95 peaked at 1.9 s between 16:12 and 16:38. The checkout error rate stayed below 0.5%, so CheckoutApiHighErrorRate did not fire.
- Checkout conversion between 16:00 and 17:00 was 11% lower than the previous Friday, an estimated 2,600 extra abandoned carts.
- No failed payments and no data loss.

## Timeline (UTC)
- 11:20 - catalog-search-api 3.14.0 synced by Argo CD (`catalog-search-api-prod`), adding `fuzziness: AUTO` on `name`, `brand` and `category_path`. In staging, p95 had gone from 90 ms to 140 ms, which was accepted.
- 16:00 - Fresh Friday starts; search traffic about 3x the morning level.
- 16:07 - search p95 above 800 ms; OpenSearch data node CPU at 95% and the search thread pool queue growing.
- 16:12 - checkout-api p95 above 400 ms.
- 16:17 - SearchLatencyHigh pages `discovery-primary`.
- 16:22 - CheckoutApiLatencyHigh pages `checkout-primary`.
- 16:25 - IC declares SEV2; `/incident new` creates `#inc-20261204-checkout-latency`.
- 16:29 - Checkout on-call sees catalog-search-api at 2.3 s p95 on **Checkout / Dependencies**; traces show the `/v1/recommendations` span dominating `GET /v1/checkout/{cart_id}`.
- 16:33 - IC approves enabling `ks.checkout.recommendations` instead of a deploy, since the Fresh Friday freeze is in force.
- 16:34 - kill switch enabled.
- 16:38 - checkout-api p95 back to 310 ms.
- 16:40 - status page updated.
- 16:42 - Discovery finds fuzzy `multi_match` queries from 3.14.0 in the slow log and fuzzy automaton work in `_nodes/hot_threads`.
- 16:45 - `ks.search.fuzzy` enabled.
- 16:51 - search p95 below 450 ms and falling. Impact ends.
- 18:30 - incident closed after the peak.
- 2026-12-07 09:10 - 3.14.1 restricts fuzzy matching to `name` with `prefix_length: 2`; both kill switches are switched off again by 10:00.

## Root cause
The direct cause was query cost. `fuzziness: AUTO` on three fields, without a prefix length, makes OpenSearch expand each search term into many candidate terms per field. At morning traffic this added about 50 ms; at three times the traffic it used all search threads, queries queued, and latency grew from milliseconds to seconds. The staging test measured cost per query, not what happens when the cluster runs out of CPU.

This became a checkout incident because of a design choice in checkout-api. The recommendations widget is a nice-to-have, but its call to catalog-search-api runs synchronously while the checkout page is built, with a 3 s client timeout. Failures of the call are hidden from the customer, but slowness goes straight into checkout latency.

## Detection
Both alerts fired as designed, 10 minutes after their thresholds were crossed. The checkout on-call first spent about 7 minutes looking at checkout-api itself before opening the dependency dashboard.

## Resolution and recovery
Two kill switches mitigated the incident without a deploy: `ks.checkout.recommendations` removed the dependency from checkout, and `ks.search.fuzzy` removed the expensive query. RB-03 was updated on 2026-12-09 to check the recommendations dependency first.

## What went well
- Kill switches worked within minutes and needed no deploy during the freeze.

## What went poorly
- A non-essential feature sat on the checkout critical path.
- The query change was never tested at peak load.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-430 | Make the recommendations call asynchronous, with a 150 ms timeout | Checkout | 2027-01-15 | In progress |
| REL-431 | Query performance test in CI: replay the top 10,000 production queries at Fresh Friday peak rate against a copy of `products_v7` | Discovery | 2027-01-29 | In progress |

## Lessons learned
Optional features must not be able to slow down the critical path. The recommendations widget was built to fail quietly, but nobody designed for it being slow, and slow turned out to be the more likely failure. A timeout that is longer than the whole latency budget gives no protection at all. On the search side, the cost of a query is only known under realistic load, so performance tests have to run at peak traffic, not at the traffic of a quiet staging cluster. Kill switches were the reason this stayed a 44-minute SEV2 and not a lost Fresh Friday.
