# Deployment & CI/CD Procedures

## Pipeline Overview
Every PR triggers: lint → unit tests → build container image → integration tests (staging).
Merges to `main` auto-deploy to staging; production deploys require a manual approval gate in
the CI dashboard.

## Deploying to Production
1. Confirm staging deploy is healthy (check the `#deploys` Slack channel for the automated status post).
2. Open the CI dashboard, find the pipeline run for your merge commit, click "Promote to Production".
3. A canary rollout serves 10% of traffic for 15 minutes before full rollout, monitored automatically
   against error-rate and latency thresholds.
4. Rollback: click "Rollback" on the same pipeline run — reverts to the previous image within ~2 minutes.

## Hotfix Process
For urgent production fixes, branch from `main`, tag the PR `hotfix`, which skips the staging soak
time but still requires 1 reviewer approval and passing tests.

## Feature Flags
New features ship behind flags managed in the internal flag service. Enable gradually by team/user
segment rather than global toggle-on, especially for anything touching billing or auth.
