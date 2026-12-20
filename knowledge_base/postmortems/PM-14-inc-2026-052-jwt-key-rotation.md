---
doc_id: PM-14
title: "INC-2026-052: Customers logged out after a JWT signing key was activated before edge-gateway refreshed its JWKS cache"
type: postmortem
incident_id: INC-2026-052
incident_date: 2026-11-18
severity: SEV2
duration_minutes: 29
services: [auth-service, edge-gateway]
team: identity
alerts: [AuthLoginFailureSpike]
related: [RB-22, RB-30, RB-16, RB-26]
---
# INC-2026-052: Customers logged out after a JWT signing key was activated before edge-gateway refreshed its JWKS cache

## Summary
On Wednesday 2026-11-18, from 10:04 to 10:33 UTC, customers who logged in or refreshed their session received tokens that edge-gateway rejected with HTTP 401. The cause was the scheduled 90-day rotation of the JWT signing key. auth-service started signing with the new key `kid=bc-2026-11` immediately after it was published, but edge-gateway caches the JWKS from `https://api.brightcart.example/.well-known/jwks.json` for 6 hours. Until that cache expired, edge-gateway did not know the new key, so every newly issued token failed validation and the web shop and app logged those customers out.

We reverted the active key to `kid=bc-2026-08` and restarted the edge-gateway pods so they fetched a fresh JWKS. Since this incident, JWT keys are rotated in two phases: a new key is published at least 24 hours before it is activated.

## Impact
- 29 minutes in which new logins and token refreshes produced unusable tokens.
- About 41,000 requests rejected with 401 and about 12,500 customers logged out. The login failure ratio peaked at 47%.
- An estimated 900 checkouts abandoned, based on the drop against the previous Wednesday. No data was exposed; the incident was a validation failure, not a security breach.

## Timeline (UTC)
- 09:52 - An Identity engineer starts the quarterly rotation. Following the procedure at the time, they add `bc-2026-11` to `prod/auth/jwt-signing-keys`, force-sync ExternalSecret `auth-jwt-signing-keys` and restart auth-service.
- 10:02 - After the procedure's 10-minute wait, they set `active_kid` to `bc-2026-11`, force-sync again and restart auth-service.
- 10:04 - New auth-service pods sign with `bc-2026-11`. edge-gateway logs `Jwks doesn't have key to match kid or alg from Jwt` for every new token.
- 10:08 - Login failure ratio passes 15%.
- 10:13 - AuthLoginFailureSpike pages `identity-primary`.
- 10:15 - On-call acks. **Identity / Auth Service** shows failures coming almost entirely from "Edge JWT rejections". The rotation from 10:02 is in `#team-identity`.
- 10:18 - SEV2 declared with `/incident new`; channel `#inc-20261118-jwt-rotation`. `platform-primary` paged for edge-gateway.
- 10:22 - `active_kid` set back to `bc-2026-08`, keeping `bc-2026-11` published. Force-sync and `kubectl -n identity rollout restart deploy/auth-service`.
- 10:26 - New tokens are signed with `bc-2026-08` again. Tokens already issued with `bc-2026-11` are still rejected.
- 10:27 - `kubectl -n edge rollout restart deploy/edge-gateway`. Restarted pods fetch the current JWKS, which contains both kids.
- 10:31 - edge-gateway rollout complete. `bc-2026-11` tokens validate too.
- 10:33 - Login failure ratio back to its baseline of about 2%. Incident mitigated.
- 2026-11-19 10:30 - `bc-2026-11` activated again, 24 hours after it was published, with no errors.

## Root cause
The rotation procedure and the edge-gateway configuration were owned by different teams and had drifted apart. When the procedure was written, edge-gateway refreshed the JWKS every 5 minutes, so "publish, wait 10 minutes, activate" was safe. In September, Platform raised the edge-gateway JWKS `cache_duration` from 5 minutes to 6 hours to stop JWKS fetch spikes after edge restarts. That change was correct for its purpose, but nobody connected it to the key rotation procedure, and the August rotation had happened before it.

Our edge-gateway configuration does not refetch the JWKS when it sees an unknown `kid`; it rejects the token. So for up to 6 hours after activation, any edge-gateway pod with a cached JWKS would reject every token signed with the new key. There was also no guardrail in auth-service: it would activate any key in the secret regardless of how recently that key had been published.

## Detection
AuthLoginFailureSpike paged 9 minutes after impact started. The failures were 401s, so EdgeGateway5xxSpike, which only counts 5xx responses, did not fire. Having edge JWT rejections in the login failure ratio was what made this alert useful.

## Resolution and recovery
We reverted to the old key and then restarted edge-gateway so its pods loaded a JWKS containing both keys. Reverting alone would have helped new logins but left customers holding `bc-2026-11` tokens logged out. The new key was activated the next day under the two-phase procedure now in RB-30.

## What went well
- The on-call linked the failures to the rotation within minutes.
- The new key stayed published during the revert, so the edge restart made both sets of tokens valid.
- The rollback of the key took one secret change and a restart.

## What went poorly
- A configuration change in one team silently invalidated another team's procedure.
- The impact grew for 9 minutes before the page, as more customers refreshed tokens.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-415 | Rewrite JWT rotation in RB-30 as two-phase: publish at least 24 h before activating, retire the old key no earlier than 24 h after activation; reference the edge-gateway 6 h JWKS cache explicitly | Identity | 2026-11-25 | Done |
| REL-416 | auth-service refuses to activate a `kid` whose `published_at` is less than 24 h old | Identity | 2026-12-09 | Done |

## Lessons learned
A key rotation is a contract between the service that signs tokens and every service that verifies them. The safe waiting time between publishing and activating a key depends on the verifier's cache, and that cache can change without the signer knowing. We now wait much longer than any known cache (24 hours against 6 hours) and let auth-service enforce the wait, so the safety of a rotation no longer depends on someone remembering a number from another team's configuration.
