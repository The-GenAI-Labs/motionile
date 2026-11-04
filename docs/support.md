# Support, deliverability and consent

This document covers the contact form and support inbox, email deliverability through SES bounce and complaint notifications, the consent record kept for the India DPDP Act, and welcome credits. Deliverability decisions are recorded in [ADR 0055](adr/0055-email-suppression-through-ses-notifications.md).

## 1. Contact form

`POST /v1/contact` (operation `support_create_contact_message`) stores a message and emails it to the address in the runtime setting `support.email`.

| Field     | Rules                  |
| --------- | ---------------------- |
| `name`    | 1 to 120 characters    |
| `email`   | A valid address, ≤ 254 |
| `subject` | 1 to 200 characters    |
| `body`    | 1 to 5000 characters   |

- A Turnstile token (action `contact`) is always required in `X-Turnstile-Token`. Signed-in senders also pass the session CSRF check, and the message records their user ID.
- The answer is `202 {"status": "received"}`. The rate limit `contact.create` allows 5 messages per hour per IP and fails closed.
- The email to support uses the template `support_message` with `Reply-To` set to the sender. The subject line is fixed, the sender's subject and name are table rows, and the body is HTML-escaped by the template engine, so a message can never inject headers or markup. When `support.email` is empty the message is only stored.

## 2. Support inbox

Admins with `support.read` use `/v1/admin/support/messages`:

| Method and path             | Operation                             | Purpose                                              |
| --------------------------- | ------------------------------------- | ---------------------------------------------------- |
| `GET /?status&cursor&limit` | `admin_support_list_contact_messages` | Newest first                                         |
| `GET /{messageId}`          | `admin_support_get_contact_message`   | The full message                                     |
| `POST /{messageId}/status`  | `admin_support_mark_contact_message`  | Mark `handled` or `spam` (`support.write`, 120/hour) |

Marking is idempotent for the same status; changing a handled message to another status answers `409 contact_message_already_handled`. Listing, reading and marking are audited (`support.messages.listed`, `support.message.read`, `support.message.marked`).

## 3. Email deliverability

- SES publishes bounce and complaint events of the configuration set `SES_CONFIGURATION_SET` to an SNS topic. The topic's HTTPS subscription points at `POST /v1/webhooks/ses` (operation `webhooks_receive_ses_notification`, rate limit `webhooks.ses`: 300/min per IP, 1200/min globally).
- The endpoint accepts only the topic in `SES_NOTIFICATIONS_TOPIC_ARN`, verifies the SNS signature (versions 1 and 2) with a certificate from `https://sns.<region>.amazonaws.com`, confirms the subscription itself, and deduplicates by SNS `MessageId`.
- Permanent bounces and complaints, in both the event-publishing (`eventType`) and identity-notification (`notificationType`) formats, add the recipient to `email_suppressions`. Transient bounces are only counted in logs.
- Every email is checked against `email_suppressions` just before it is sent. A suppressed address is skipped and the skip is recorded as the audit entry `notifications.email_suppressed` (template name only, never the address).
- `GET /v1/users/me` returns `deliverable: false` on a suppressed email contact and the notice `email_suppressed` in `notices` when the primary email is suppressed. The web app shows: "Emails to this address bounced or were marked as spam, so we stopped sending them. Add another email address or contact support."

### Suppression admin

| Method and path                                    | Permission          | Operation                          |
| -------------------------------------------------- | ------------------- | ---------------------------------- |
| `GET /v1/admin/support/suppressions?search&cursor` | `support.read`      | `admin_support_list_suppressions`  |
| `POST /v1/admin/support/suppressions`              | `moderation.manage` | `admin_support_create_suppression` |
| `DELETE /v1/admin/support/suppressions/{id}`       | `moderation.manage` | `admin_support_delete_suppression` |

Removing a suppression re-enables mail to an address that bounced or complained, so it needs the trust permission (`moderation.manage`) and the `moderation.write` rate limit.

### Owner setup

1. Apply the OpenTofu SES and SNS resources (the ops runbook); the subscription confirms itself once the API is live, because the endpoint fetches the `SubscribeURL` after verifying the signature.
2. Set `SES_NOTIFICATIONS_TOPIC_ARN` and `SES_CONFIGURATION_SET` (written by OpenTofu as `infra` SSM parameters). Deployed APIs refuse to start without the topic ARN.
3. Set the runtime setting `support.email` in the admin console.
4. Check the SNS console shows the subscription as confirmed; if it stays pending, the API logs `notifications.sns_confirmation_*`.

## 4. Consent record (DPDP)

- `POST /v1/auth/register` requires `acceptedTermsVersion` and `acceptedPrivacyVersion`, which must equal the runtime settings `legal.terms_version` and `legal.privacy_version`; otherwise it answers `409 consent_version_outdated` with `currentTermsVersion` and `currentPrivacyVersion`. The check runs before the account lookup, so it reveals nothing about existing accounts.
- When a new account is created, one `user_consents` row per document is written in the registration transaction with the time, IP and user agent and context `registration`.
- OAuth sign-up passes the same two fields as query parameters of `GET /v1/auth/oauth/{provider}/start` (or the body of the authenticated POST). They travel in the single-use OAuth state, and a new account created by the callback records them with context `oauth_registration` when they still match the current versions.
- `consentRequired` on `GET /v1/auth/me` and on `GET /v1/users/me` (with the notice `consent_required`) is true when the latest accepted version of either document differs from the current one, which includes OAuth accounts created without the fields and accounts from before Phase 12. The web app then asks the user to accept and calls `POST /v1/users/me/consents` with `termsVersion` and `privacyVersion` (rate limit `consents.write`, 10/hour). `GET /v1/users/me/consents` returns the current versions and the history.
- `user_consents` is append-only. The data export contains it (`consents.json`). It is deleted with the account, or by the purge when the account is anonymized.

## 5. Welcome credits

When a contact verification turns a `pending_verification` account `active`, and when an OAuth sign-up creates an account, the users module grants `onboarding.welcome_credits` credits as a `promo` lot through `CreditsService.grant` in the same transaction, with the idempotency key `welcome:<userId>`. Zero disables it. A re-login never grants again, and a changed amount never grants a second lot, because the ledger refuses the key.
