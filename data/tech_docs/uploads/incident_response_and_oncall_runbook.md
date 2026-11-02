# Incident Response & On-Call Runbook

Document No. ENG-2026-03 | Effective: 1 November 2026 | Owner: Platform Engineering | Version 1.0

## Severity Levels
| Severity | Definition | Response time | Example |
|---|---|---|---|
| SEV-1 | Full outage or data loss affecting customers | Acknowledge in 5 min | Payments API down |
| SEV-2 | Major feature degraded for many customers | Acknowledge in 15 min | Login latency above 5s |
| SEV-3 | Minor degradation or internal-only impact | Next business day | Admin dashboard slow |

## On-Call Rotation
- Each team runs a weekly on-call rotation, Monday 10:00 IST to the following Monday 10:00 IST.
- Rotations are managed in PagerDuty. Swaps must be added in PagerDuty at least 48 hours ahead.
- Engineers join the rotation after 3 months in the team and one shadow shift.
- On-call engineers receive an allowance of INR 5,000 per week, plus one compensatory day off for
  any week with a SEV-1 page outside working hours.

## Declaring an Incident
1. Anyone can declare an incident by running `/incident declare` in Slack.
2. The bot creates a dedicated channel named `#inc-<date>-<short-name>` and pages the on-call.
3. The on-call engineer becomes Incident Commander (IC) until they hand over explicitly.
4. For SEV-1, the IC also pages the Engineering Manager on duty and posts an update to
   `#status-internal` every 30 minutes.

## Roles During an Incident
- **Incident Commander:** coordinates, makes decisions, and owns communication. Does not debug.
- **Operations lead:** investigates and applies fixes.
- **Communications lead:** updates the public status page for SEV-1 and SEV-2 within 15 minutes of
  declaration.

## Mitigation First
Prefer the fastest safe mitigation over a root-cause fix:
- Roll back the last deploy using "Rollback" on the pipeline run (see Deployment & CI/CD Procedures).
- Turn off the feature flag for the affected feature.
- Scale up the affected service, or fail over to the secondary region.

## Postmortems
- A blameless postmortem is required for every SEV-1 and SEV-2.
- The draft is due within 3 business days of resolution, using the template in the Engineering wiki.
- Postmortems are reviewed in the weekly Reliability Review on Wednesdays at 16:00 IST.
- Action items are tracked in Jira with the label `postmortem` and must have an owner and due date.

## Escalation Contacts
- Platform and auth incidents: Rohan Mehta (Tech Lead, Platform).
- Infrastructure, Kafka, and CI/CD incidents: Sara Kim (DevOps, Infra).
- Payments incidents: Dev Patel (Backend, Payments).
