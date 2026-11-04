# 55. Email suppression through SES notifications

- Status: Accepted
- Date: 2026-11-04
- Refines: [ADR 0014](0014-transactional-notifications.md)

## Context

Motionile sends transactional email through Amazon SES. Mail to addresses that hard-bounce or whose owners report it as spam hurts the account's sending reputation, and SES can pause sending for an account with high bounce or complaint rates. Phase 12 has to process SES bounce and complaint notifications, never mail a suppressed address again, and tell the user to fix their contact. SES publishes these events to an Amazon SNS topic, and SNS delivers them to an HTTPS endpoint that anyone on the internet can also call.

## Decision

- **One endpoint, verified like SNS's own SDKs.** `POST /v1/webhooks/ses` accepts only messages whose `TopicArn` equals `SES_NOTIFICATIONS_TOPIC_ARN`. It then verifies the SNS signature: `SignatureVersion` `1` (SHA1withRSA) or `2` (SHA256withRSA, which the topic is configured to use), with the documented string to sign (`Message`, `MessageId`, `Subject` when present, `Timestamp`, `TopicArn`, `Type`, or `Message`, `MessageId`, `SubscribeURL`, `Timestamp`, `Token`, `TopicArn`, `Type` for subscription messages). The signing certificate URL must be `https://sns.<topic region>.amazonaws.com/...pem`; the certificate is fetched through `SafeHttpClient` pinned to that host, cached in Redis for 24 hours, and must be inside its validity period. Without a configured topic the endpoint answers `404 ses_notifications_disabled`.
- **Self-confirming subscription.** A verified `SubscriptionConfirmation` is confirmed by fetching its `SubscribeURL`, which must be on the same SNS host and name the configured topic. This lets OpenTofu create the subscription with `endpoint_auto_confirms = true`.
- **Both payload formats.** The SES payload is read from `eventType` (configuration-set event publishing) or `notificationType` (identity notifications). `Permanent` bounces suppress each bounced recipient with reason `bounce`; every complaint suppresses with reason `complaint`; transient and undetermined bounces only add to a log count. Unknown fields and event types are ignored.
- **Processed inline, deduplicated.** Each message is claimed by its `MessageId` in Redis for 14 days and released again if processing fails, so SNS retries work. The work is one upsert per recipient, so it runs in the request instead of a queue. `source_event` stores the SNS message ID, and `details` keeps only bounce and complaint types and feedback IDs, never SMTP diagnostics.
- **Enforced at delivery.** The notifications task checks `email_suppressions` before every email; a suppressed address is skipped, logged without the address, and recorded as an `audit_log` entry `notifications.email_suppressed` with the template name. WhatsApp delivery is not affected.
- **Visible to the user.** `GET /v1/users/me` marks each contact with `deliverable` and adds the notice `email_suppressed` when the primary email is suppressed, so the web app can ask the user to update it.
- **Admin control.** `GET /v1/admin/support/suppressions` needs `support.read`. Adding a manual suppression and removing one need `moderation.manage`, because removing a suppression re-enables mail to an address that bounced or complained and is a trust decision, not routine support. Every change is audited without the address in the metadata.
- **Retention.** Suppressions stay until an admin removes them. The user purge deletes the entries for the purged user's own addresses.

## Consequences

- A forged or replayed notification cannot suppress arbitrary addresses: it needs a valid SNS signature for the configured topic.
- Certificate checks follow the AWS host and HTTPS rules; full chain validation against a CA bundle is not done, so trust rests on TLS to the regional SNS host. This is recorded as a residual risk.
- The configuration set (`SES_CONFIGURATION_SET`) must be attached to outgoing mail for event publishing; it already is when the variable is set.
- A user whose only email is suppressed receives no email, including sign-in codes, until they add a working contact or an admin removes the suppression.
