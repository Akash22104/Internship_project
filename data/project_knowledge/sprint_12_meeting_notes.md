# Sprint 12 Planning Meeting — Notes

**Date:** 2026-06-15
**Attendees:** Priya (PM), Rohan (Tech Lead), Ananya, Dev, Sara

## Summary
Reviewed Sprint 11 carryover (3 items) and planned Sprint 12 scope around the payment retry logic
and the auth-service rate-limit rollout.

## Decisions
- Payment retry backoff will use exponential backoff with jitter, max 5 retries.
- Rate-limit rollout for `/login` will ship behind a feature flag, enabled for 5% of traffic first.
- Deferred: the notification-service Kafka migration, moved to Sprint 13 due to dependency on the
  infra team's Kafka cluster upgrade.

## Action Items
1. **Rohan** — finalize the retry backoff design doc by 2026-06-18.
2. **Ananya** — implement the feature flag gating for `/login` rate limiting, due 2026-06-20.
3. **Dev** — write integration tests for payment retry edge cases (network timeout, partial failure).
4. **Sara** — coordinate with infra team on Kafka cluster upgrade timeline for Sprint 13.
5. **Priya** — update the roadmap doc to reflect the notification-service migration slip.

## Open Questions
- Should retry attempts be visible to the customer in the order status UI? (Priya to check with design)
