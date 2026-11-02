# Sprint 13 Planning Meeting — Notes

**Date:** 2026-06-29 | **Attendees:** Rohan, Ananya, Dev, Sara, Priya

## Summary
Reviewed Sprint 12 outcomes and planned Sprint 13 around the notification-service Kafka migration
deferred from Sprint 12, plus the full rollout of login rate limiting.

## Sprint 12 Outcomes
- Payment retry backoff (exponential with jitter, max 5 retries) shipped in `payment-service`
  v2.4.0. No duplicate charges reported since release.
- Login rate limiting (`auth.rate_limit_login`) ran at 5% of traffic for 48 hours with 2
  false-positive lockouts, both from a shared office IP.

## Decisions
- Ramp `auth.rate_limit_login` to 100% of traffic on 2026-07-02, after adding the office egress IPs
  to an allowlist.
- The notification-service Kafka migration proceeds this sprint. The schema registry dependency was
  resolved by Sara in Sprint 12.
- Migration runs in dual-write mode (old queue and Kafka) for 1 week before cutting over.
- The analytics dashboard redesign moves to Sprint 14.

## Action Items
1. **Rohan** — add the office egress IPs to the rate-limit allowlist by 2026-07-01.
2. **Sara** — set up Kafka topics and consumer groups for notification-service by 2026-07-03.
3. **Ananya** — implement dual-write in notification-service behind the flag
   `notifications.kafka_dual_write` by 2026-07-07.
4. **Dev** — add idempotency keys to payment notification events by 2026-07-08.
5. **Priya** — confirm the Sprint 14 scope for the analytics dashboard with stakeholders by 2026-07-10.

## Risks
- Consumer lag during dual-write could delay deploy notifications in `#deploys`. Sara will add a
  lag alert at 30 seconds.
- Cutover needs a rollback plan: turning off `notifications.kafka_dual_write` returns all traffic to
  the old queue.

## Open Questions
- Should the rate-limit allowlist also cover the VPN egress IPs? Rohan to check with the IT Helpdesk.
