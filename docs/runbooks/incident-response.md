# Incident response

What to do when production misbehaves: how to rate the incident, the first 15 minutes, how to talk to users, and the postmortem. Motionile is run by a small team, so one person is usually both the incident lead and the person fixing it; the steps still apply, they just go faster.

## Severity levels

| Level | Meaning                                                                                        | Examples                                                                                                                     | Response                                                           |
| ----- | ---------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| SEV1  | Users cannot use the product, money or personal data is at risk, or a security control failed. | API down; payments captured without credits; a data leak; system prompts or tokens exposed; publishing to the wrong account. | Drop everything. Status update within 30 minutes, then every hour. |
| SEV2  | A core journey is broken or badly degraded for many users, with no money or data at risk.      | Video jobs failing above 20 percent; renders stuck; MCP connector failing; one publishing platform failing for everyone.     | Start within 30 minutes during the day, within 2 hours at night.   |
| SEV3  | A minor feature is broken, or a problem affects few users and has a workaround.                | One template renders badly; slow admin pages; a single user's stuck job.                                                     | Next working day.                                                  |

When in doubt, rate higher and lower it later. A security incident is SEV1 until proven otherwise. A personal data breach also starts the breach clock below.

## The first 15 minutes

1. **Acknowledge.** Reply "investigating" on the alarm email thread or the incident channel, and note the time. Open an issue labelled `incident` titled `<SEV> <short description>`; the timeline goes there.
2. **Look.** Open the dashboard `motionile-production-overview` and list what is firing:

   ```bash
   aws cloudwatch describe-alarms --region ap-south-1 --alarm-name-prefix motionile-production- --state-value ALARM \
     --query 'MetricAlarms[].[AlarmName,StateUpdatedTimestamp,StateReason]' --output table
   curl -fsS https://api.<DOMAIN>/health/ready
   curl -fsS https://api.<DOMAIN>/health/live
   ```

   The last line prints the running release. Then follow the alarm's section in [alarms.md](alarms.md).

3. **Did something change?** Check the last deployment (`gh run list --repo "$repo" --workflow deploy-production.yml --limit 3`), feature flag and runtime setting changes (**Admin → Flags**, **Admin → Settings**, and the audit log), and provider status pages (Anthropic, OpenAI, ElevenLabs, Razorpay, Neon, AWS Health Dashboard).
4. **Stop the bleeding before finding the root cause.** In rough order of preference:
   - Turn off the feature: a `publishing.<platform>` flag, `publishing.enabled`, or the runtime limits (for example the LLM daily spend cap) in the admin console.
   - Roll back the last release ([deploy-and-rollback.md](deploy-and-rollback.md#roll-back-by-hand)) after the migration check.
   - Block an abusive MCP client or API key in the admin console, or suspend an abusive account.
   - Sign out every user when sessions or signing keys may be compromised ([auth.md](auth.md#sign-out-everyone)).
   - Scale down work: `compose.sh stop worker-generation worker-render` pauses new videos while the API stays up; jobs wait in the queue and resume when the workers start.
5. **Post the first status update** (template below) once you know the user impact, even if the cause is unknown.

## Communication

Keep updates short, factual and free of internal detail: never paste logs, tokens, user data or internal hostnames into a public update.

First update:

```text
Subject: [Motionile] Investigating: <what users see, for example "videos are not finishing">

We are investigating a problem where <user-visible symptom> since <HH:MM UTC>.
<What still works, for example "Your existing videos and credits are safe.">
Next update by <HH:MM UTC>.
```

Update:

```text
Subject: [Motionile] Identified: <symptom>

We have found the cause and are <rolling back a release / waiting for a provider / applying a fix>.
<Workaround if any.> Credits for videos that failed are released automatically.
Next update by <HH:MM UTC>.
```

Resolution:

```text
Subject: [Motionile] Resolved: <symptom>

The problem that <symptom> between <HH:MM> and <HH:MM UTC> is fixed. <What users need to do, usually nothing.>
<If money was affected: "Any payment that did not add credits has been credited or refunded; contact support@<DOMAIN> if anything looks wrong.">
We are sorry for the disruption.
```

Send updates to affected users by email for SEV1 and long SEV2 incidents (through the support mailbox), and pin the latest one where users look first (the site banner or social account the owner uses).

### Personal data breaches

If personal data was, or may have been, accessed by someone who should not have it:

1. Contain it first (revoke credentials, rotate keys with [secrets-rotation.md](secrets-rotation.md), block the access path).
2. Preserve evidence: export the relevant CloudWatch logs and audit log entries before retention removes them.
3. Notify affected users without delay with the nature, extent and timing of the breach, its likely consequences, what Motionile did, what they can do and a contact, and notify the Data Protection Board of India without delay and with the detailed report within 72 hours (DPDP Rules 2025, Rule 7). The owner and legal counsel decide the wording; this runbook only sets the clock.

## Closing the incident

The incident is over when the alarms are `OK`, the user-visible symptom is gone and the resolution update is sent. Record the end time on the issue.

## Postmortem

Write one for every SEV1 and SEV2 within five working days, blameless: describe what the system and the process allowed, not who made a mistake. Put it in the incident issue.

```markdown
# Postmortem: <title>

- Severity: <SEV1|SEV2>
- Start / detected / mitigated / resolved (UTC): <times>
- Release running: <version from /health/live>
- Author: <name>

## Impact

Who was affected, for how long, and what they saw. Number of failed jobs, payments, publications; credits released or refunded.

## Timeline

| Time (UTC) | Event |
| ---------- | ----- |
|            |       |

## Root cause

What failed and why it was possible.

## Detection

Which alarm or report found it, and how long after the start. Did an alarm link to the right runbook?

## What went well and what did not

## Action items

| Action | Owner | Issue | Due |
| ------ | ----- | ----- | --- |
|        |       |       |     |
```

Every action item is an issue. Fix a runbook step that did not match reality in the same week.

## Practise

Before go-live, and twice a year after, run a test incident: force an alarm on staging with `aws cloudwatch set-alarm-state --alarm-name motionile-staging-task-failures --state-value ALARM --state-reason "Incident drill"`, then follow this runbook from step 1 to a written mini postmortem. Record it in [go-live-checklist.md](go-live-checklist.md).
