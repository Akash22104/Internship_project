# Known Bugs & Fixes Log

## BUG-441: Payment retries duplicate charges on network timeout
**Symptom:** If the payment gateway times out but the charge actually succeeded, our retry logic
would charge the customer a second time.
**Root cause:** Retry logic didn't check for an existing idempotency key before resubmitting.
**Fix:** Added idempotency-key check against the payment gateway's transaction log before every
retry attempt. Fixed in `payment-service` v2.3.1.

## BUG-398: Slack notifications delayed by up to 10 minutes
**Symptom:** Deploy notifications to `#deploys` sometimes arrived 10+ minutes late.
**Root cause:** Notification-service was retrying failed webhook posts with a fixed 10-minute
backoff instead of exponential backoff.
**Fix:** Switched to exponential backoff (1s, 2s, 4s...) capped at 30s. Fixed in
`notification-service` v1.8.0.

## BUG-512: VPN disconnects mid-session for remote employees
**Symptom:** GlobalProtect VPN drops after ~2 hours for some users, even with active traffic.
**Root cause:** Idle-timeout was being triggered by a misconfigured keep-alive interval on certain
network configurations.
**Fix:** IT increased the keep-alive ping interval; workaround if it recurs is to reconnect
manually — permanent fix pending a GlobalProtect client update from the vendor.
