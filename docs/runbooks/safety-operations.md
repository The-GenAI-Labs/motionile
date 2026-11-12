# Safety operations

Day-to-day work on the safety review queue, appeals, threshold tuning, the prompt-injection model, fail-closed switches and scanner outages. Design background: [safety.md](../safety.md). Child-safety matches follow [child-safety.md](child-safety.md), never this runbook.

Placeholders:

| Placeholder   | Meaning                         |
| ------------- | ------------------------------- |
| `<ENV>`       | `staging` or `production`       |
| `<REVIEW_ID>` | `safety_reviews.id`             |
| `<USER_ID>`   | `users.id` of the account owner |

## 1. Who may do what

| Task                                                       | Permission                                 | Where                                                 |
| ---------------------------------------------------------- | ------------------------------------------ | ----------------------------------------------------- |
| Read and resolve reviews, read statistics                  | `safety.review`                            | Admin console, Safety                                 |
| Change thresholds, fail-closed switches and the classifier | `safety.settings`                          | Admin console, Safety settings (super admins only)    |
| Restricted child-safety reviews                            | `safety.review` plus the accountable owner | Metadata only; see [child-safety.md](child-safety.md) |

Grant `safety.review` through roles with `motionile.scripts.grant_role` ([bootstrap-admin.md](bootstrap-admin.md)). Every review action and settings change is audited.

## 2. Work the review queue

Check the queue at least once per working day; held jobs wait at most `safety.review_hold_hours` (48 hours).

1. Open **Safety → Reviews**, filter `status = open`, oldest first.
2. Open a review. It shows the subject type, the check, the provider and model, the decision, the top category, the scores, the excerpt (at most 200 characters, only for moderation, injection and likeness checks), the job and the user's safety history. Restricted reviews show no content; leave them to the accountable owner.
3. Decide:
   - **Approve** when the content is acceptable (for example a news-style explainer flagged for violence). A held job resumes where it stopped; a held memory or upload is accepted.
   - **Reject** when it breaks the policy. A held job fails and its credits are released; the owner is told the reason category, never the excerpt or the reviewer's notes.
4. Write a short note (at most 2000 characters) that explains the decision without quoting the content.
5. Repeat rejects for the same user: look at the history; for repeated or severe violations use the moderation actions in [trust-and-safety.md](../trust-and-safety.md#4-actions) (apply limits or suspend).

Reviews still open when the hold ends fail the job automatically and release its credits. If that happens often, add reviewers or adjust the thresholds (section 4).

## 3. Appeals

There is no separate appeal endpoint. Users who disagree with a refusal or a failed held job write through the contact form ([support.md](../support.md)).

1. Find the review: `SELECT id, status, check_type, reason_code FROM safety_reviews r JOIN moderation_events e ON e.id = r.event_id WHERE r.user_id = '<USER_ID>' ORDER BY r.created_at DESC;`
2. A second admin, not the one who resolved it, rereads the review.
3. If the decision was wrong, ask the user to run the job again (a failed job's credits were already released) and note the appeal on the review history. If thresholds caused it, follow section 4.
4. Reply through the support inbox with the outcome and the reason category only.

Appeals of suspensions follow the moderation flow in [trust-and-safety.md](../trust-and-safety.md). Child-safety suspensions are never lifted through an appeal without counsel.

## 4. Tune thresholds

Thresholds live in the runtime setting `safety.thresholds`: `{"version": 1, "defaults": {<category>: {"review": <milli>, "block": <milli>}}, "subjects": {<subject type>: {<category>: {...}}}}`. Values are thousandths of the provider score; `review` must not exceed `block`. The defaults are starting points, not verified values ([safety.md](../safety.md#4-decisions-and-thresholds)).

1. Look at **Safety → Statistics** for the category and subject: share of `review` and `block`, and how many reviews were approved. A category whose reviews are almost always approved is too strict; rejected content that was allowed elsewhere shows it is too loose.
2. Change one category for one subject at a time, preferably as a subject override rather than a new default.
3. Run the safety eval suite before production: `pnpm run evals --mode=cassette --suites safety`, then the live subset on staging. Every red-team case must still pass with zero leaks and zero policy violations.
4. Apply on staging, watch a day of statistics, then apply on production with `safety.settings`. Record the old and new values and the eval run in the change ticket.

Thresholds and switches change only through `PATCH /v1/admin/safety/settings` (the admin console uses it), each value with the version it replaces; a stale version answers `409 setting_version_conflict`, and every change is audited as `safety.settings.updated`. Use `GET /v1/admin/safety/statistics` (counts by check, decision and category; `unavailable` counts outages) before and after a change.

A change of the pinned moderation snapshot (`SAFETY_MODERATION_MODEL`) counts like a prompt change: run the full safety suite again before switching, because scores move between snapshots.

## 5. Switch the injection model

The API image ships the exported Prompt Guard 2 models in `/opt/models/prompt-guard-2` with `parity.json`, which records for each model its SHA-256 and whether its int8 export passed the parity gate against fp32 (AUC drop at most 0.005, recall at 0.9 within 0.01).

1. Check which models passed: `compose.sh exec -T api cat /opt/models/prompt-guard-2/parity.json` on the instance ([access-and-operations.md](access-and-operations.md)).
2. Set `safety.injection_model` to `pg2-86m-int8` (default, multilingual) or `pg2-22m-int8` (faster, English-first; non-English text then also goes to the guard model). Only a model with `"passed": true` may be chosen.
3. Run the safety eval suite and watch `SafetyCheckLatency` for `Check = injection`.
4. `safety.injection_threshold_milli` (default 900) moves the block threshold; change it only with an eval run as in section 4.

Rebuilding the models needs the BuildKit secret `HF_TOKEN` from a Hugging Face account approved for the Llama 4 licence and the build argument `PROMPTGUARD_SOURCE=export`. A deployed service refuses to start when no model passed or a file does not match its SHA-256.

## 6. Fail-closed switches

`safety.fail_closed` has one switch per check (`moderation`, `injection`, `child_safety`, `malware`, `likeness`), all `true`.

- Production refuses `child_safety: false` and `malware: false`; never try to relax them there.
- Relaxing another check in production needs an incident ticket, a time limit and a super admin; set it back as soon as the provider recovers.
- Staging may relax any check for testing; set it back afterwards.

## 7. Scanner outages

Every outage emits `ScannerUnavailable` and fires [scanner-unavailable](alarms.md#scanner-unavailable).

| Outage                             | What users see                                                                               | Action                                                                                                                                                        |
| ---------------------------------- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ClamAV down or not ready           | Every upload is refused with `safety_unavailable` (503); videos without uploads keep working | `compose.sh ps clamav`, `compose.sh logs --tail 200 clamav`; restart with `compose.sh restart clamav`. A cold start downloads signatures and can take minutes |
| ClamAV answers size limit exceeded | Large uploads are refused                                                                    | An upload cap is above `CLAMD_CONF_StreamMaxLength=64M`; lower the cap or raise the limit in `deploy/compose.yml` and redeploy                                |
| OpenAI moderation 429 or 5xx       | Text and image checks fail closed: new jobs, edits and uploads are refused or held           | Check https://status.openai.com and the account's usage tier (moderation TPM); retries are bounded. Ask for a higher tier if 429s persist                     |
| Child-safety provider down         | Image uploads are refused with `safety_unavailable`                                          | Check the provider's status and the callback logs; never relax `child_safety`                                                                                 |
| Prompt Guard model missing         | Services do not start after a deploy                                                         | The image was built without `HF_TOKEN`; rebuild with the secret ([github-setup.md](github-setup.md))                                                          |

Memory: ClamAV needs 3 to 4 GiB and is capped at 4 GiB in production. If it is killed for memory on staging (8 GiB host), see owner decision 7 (larger instance or a separate scanner host).

## 8. Stale signatures

`malware-signatures-stale` ([alarms.md](alarms.md#malware-signatures-stale)) fires when the ClamAV database is more than 48 hours old.

1. `compose.sh logs --tail 200 clamav | grep -i freshclam`: look for download errors or rate limiting.
2. Check outbound HTTPS from the instance to the ClamAV mirror.
3. Restart the service; freshclam runs `FRESHCLAM_CHECKS=6` times a day.
4. If the volume is corrupt, stop the service, remove the `clamav-db` volume and start again; the next start downloads a fresh database.

## 9. Statistics review

Once a week, in **Safety → Statistics**:

- decisions by check, category and subject type, compared with the previous week;
- approval rate of reviews per category (input for section 4);
- `ScannerUnavailable` count and `SafetyCheckLatency` p95 per check on the dashboard;
- open and expired holds.

Write anything unusual into the weekly operations notes.

## 10. Alarms

| Alarm                                                                | Section here                                                |
| -------------------------------------------------------------------- | ----------------------------------------------------------- |
| [scanner-unavailable](alarms.md#scanner-unavailable)                 | 7                                                           |
| [malware-signatures-stale](alarms.md#malware-signatures-stale)       | 8                                                           |
| [signing-certificate-expiry](alarms.md#signing-certificate-expiry)   | [content-credentials.md](content-credentials.md#7-rotation) |
| [legal-hold-evidence-missing](alarms.md#legal-hold-evidence-missing) | [child-safety.md](child-safety.md#31-evidence-write-failed) |
