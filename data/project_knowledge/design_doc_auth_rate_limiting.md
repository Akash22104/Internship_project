# Design Doc: Auth Service Rate Limiting

**Author:** Rohan | **Status:** Approved | **Date:** 2026-06-10

## Problem
The `/login` endpoint has no rate limiting, making it vulnerable to credential-stuffing attacks.
Recent security audit flagged this as a medium-severity finding.

## Proposed Solution
Add a token-bucket rate limiter at the API gateway layer, keyed by (IP, email) pair:
- 5 login attempts per minute per IP.
- 10 login attempts per minute per email (across all IPs), then lock the account for 30 minutes.
- Rate limit state stored in Redis with a 1-minute sliding window.

## Rollout Plan
Ship behind a feature flag (`auth.rate_limit_login`), enable for 5% of traffic initially, monitor
false-positive lockouts for 48 hours, then ramp to 100%.

## Alternatives Considered
- **Fixed window counters**: simpler but has burst issues at window boundaries — rejected.
- **CAPTCHA after N failures**: good UX fallback, deferred to a follow-up (Sprint 13) rather than
  blocking this rollout.

## Monitoring
Alert if lockout rate exceeds 0.5% of daily active users, or if login latency p95 increases by
more than 20ms due to the Redis round-trip.
