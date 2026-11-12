# Child safety

What Motionile does when an uploaded image matches or is suspected to be child sexual abuse material (CSAM), how the evidence is preserved, and what Indian law requires afterwards. Design background: [safety.md](../safety.md), [ADR 0065](../adr/0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md). Retention rules: [retention.md](../db/retention.md).

**This runbook is not legal advice.** The legal sections summarize sources read on 2026-11-05 and list in section 9 what legal counsel must confirm before launch. Until counsel signs off, treat every legal statement here as provisional.

Placeholders:

| Placeholder   | Meaning                                                                                                                                                |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `<ENV>`       | `staging` or `production`                                                                                                                              |
| `<BUCKET>`    | Media bucket name: `grep -E '^STORAGE_BUCKET=' /srv/motionile/.env` on the instance, or `tofu output -raw media_bucket_name` in `infra/aws/envs/<ENV>` |
| `<REVIEW_ID>` | `safety_reviews.id` of the restricted review                                                                                                           |
| `<USER_ID>`   | `users.id` of the uploader                                                                                                                             |

## 1. Owners

| Role                                                                 | Person | Backup |
| -------------------------------------------------------------------- | ------ | ------ |
| Accountable reporting owner (POCSO s.19 to s.21; "person in charge") | OPEN   | OPEN   |
| Legal counsel                                                        | OPEN   | OPEN   |
| Evidence custodian (can be added to `legal_hold_custodian_arns`)     | OPEN   | OPEN   |
| Grievance Officer under the IT Rules                                 | OPEN   | OPEN   |

These are owner decision 2. Fill them in before production launch; the go-live checklist blocks on it.

## 2. Detection

Every user-uploaded image (avatars, logos, scene images, images inside skills) is scanned by the child-safety provider before any other image check and before any general moderation API sees it. Images from Motionile's own generators skip this scanner but not moderation.

| Result                                                                      | What it means                               | Action                                                                                      |
| --------------------------------------------------------------------------- | ------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Hash match (`hash_verdict = match`, match kind CSAM or sexual exploitation) | The image matches a known hash set          | Section 3, then section 5                                                                   |
| Classifier `suspected_csam` at or above the operator threshold              | The classifier suspects new material        | Section 3, then mandatory human review in the restricted queue, then section 5 if confirmed |
| Classifier `adult`                                                          | Adult content without a child-safety signal | Ordinary policy block (no nudity); no reporting path                                        |
| `unscorable` (image too small)                                              | The classifier could not score it           | Allowed only if every other check passes                                                    |
| `unavailable`                                                               | The provider did not answer                 | Upload refused (`safety_unavailable`); production always fails closed                       |

Matches on Hive's `"hashSet": "test"` come from Thorn's test set and are ignored. `HiveConfig.honour_test_hash_set` exists only for staging drills and is set in the factory, never through a setting.

## 3. Immediate steps (automatic)

The application does these in one flow when a match or suspicion is recorded; the operator only checks they happened.

1. The upload is refused. The user sees a generic refusal; the reason is never explained to them.
2. The account is suspended through `UsersService.suspend`: sessions are revoked, MCP grants and API keys are revoked on `user.suspended`.
3. The original bytes are written once to `legal-hold/<REVIEW_ID>/<sha256>` in `<BUCKET>`, before anything is recorded, with a single `PutObject` that carries `If-None-Match: *` and a `ChecksumSHA256` that S3 verifies; nothing reads them back. A `412 PreconditionFailed` counts as already preserved because the key is content-addressed. Nothing else stores them; no copy goes to `media/`, `work/` or any provider other than the child-safety provider.
4. A restricted review (`safety_reviews.is_restricted = true`) is opened with `legal_hold_until` set to at least 180 days after the match. The review shows the decision, the hash, the provider request ID, timestamps and the account history, never the image, a thumbnail or a blurred view.
5. The event `safety.child_safety_match` is published and the accountable owner is notified.

Check:

```sql
SELECT id, status, is_restricted, legal_hold_until, created_at
FROM safety_reviews
WHERE id = '<REVIEW_ID>';

SELECT status FROM users WHERE id = '<USER_ID>';
```

Expected result: the review is `open`, `is_restricted` is true, `legal_hold_until` is in the future, and the user is `suspended`.

### 3.1 Evidence write failed

The alarm [legal-hold-evidence-missing](alarms.md#legal-hold-evidence-missing) (log event `safety.legal_hold_evidence_missing`, critical) means the evidence write failed after three attempts. The match, the event, the restricted review and the suspension still happened; only the bytes are missing.

1. Treat it as an incident ([incident-response.md](incident-response.md)) and tell the accountable owner at once.
2. Find the review ID in the log line (`review_id`); the review row exists.
3. Check why the write failed: the instance role and the bucket policy (`aws s3api get-bucket-policy`), S3 errors in the worker or API logs.
4. If the original upload still exists in the user's request path (it usually does not, because refused uploads are never stored), ask counsel before collecting it again. Never re-run the upload yourself with the material.
5. Record in the incident ticket that evidence for `<REVIEW_ID>` is missing and why, for the report to the authority.

Never:

- open, download, forward or screenshot the image, including "to check" it; moderators and the user can never re-download it;
- lift the suspension before the review is closed;
- send the image or its URL to OpenAI, another moderation API, email, chat or a ticket system;
- delete the account: the user purge anonymizes a user under legal hold instead of deleting it.

## 4. Preservation

- **Where:** `legal-hold/<REVIEW_ID>/<sha256>` in the media bucket. The bucket policy denies `GetObject`, `DeleteObject` and `PutObject` without `If-None-Match` on `legal-hold/*` for every principal except the roles in the OpenTofu variable `legal_hold_custodian_arns`, which is empty by default. The application can write a new object once and can never read, overwrite or delete it. The prefix is exempt from every lifecycle rule and from the user purge.
- **How long:** at least 180 days, or longer when a court or an authorised agency requires it (IT Rules 2021 as amended on 10.02.2026, rule 3(1)(g): preserve removed information and records "without vitiating the evidence"). Registration data of a cancelled account is kept 180 days (rule 3(1)(h)). `moderation_events` rows of the match stay while the hold lasts.
- **Why it may be kept at all:** POCSO s.15 makes storing such material an offence except for reporting or for use as evidence in court. Motionile keeps it only for those purposes, under restricted access.
- **Alternative:** a separate bucket with S3 Object Lock instead of the prefix is owner decision 3.

### 4.1 Release or export evidence

Only when the authority asks for the material, or after `legal_hold_until` has passed and counsel confirms no hold remains.

1. Record the request (authority, reference, date) and counsel's approval in the incident ticket.
2. An account administrator adds the custodian role ARN to `legal_hold_custodian_arns` in `infra/aws/envs/<ENV>/terraform.tfvars`, opens a pull request and applies it ([bootstrap-aws.md](bootstrap-aws.md)). CloudTrail records the policy change.
3. The custodian, and only the custodian, copies or deletes the named object exactly as the authority instructs. Never transmit the material except as the authority instructs.
4. Remove the ARN again and apply. Record in the ticket what was done, when and by whom.
5. Close the review with a note that names the ticket, never the content.

## 5. Reporting under Indian law

Report "without unnecessary delay". The accountable owner (section 1) files the report; counsel confirms the channel (section 9).

| Source                                                             | Obligation (as summarized; counsel to confirm)                                                                                                                                                                                                   |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| POCSO Act 2012 s.2(1)(da)                                          | "Child pornography" includes "digital or computer generated image indistinguishable from an actual child", so AI-generated imagery is covered. This is why people generation is disabled                                                         |
| POCSO s.19(1)                                                      | Anyone with apprehension or knowledge of an offence shall inform the Special Juvenile Police Unit (SJPU) or the local police. s.19(7): no liability for information given in good faith                                                          |
| POCSO s.20                                                         | Personnel of "media … or studio or photographic facilities" coming across sexually exploitative material of a child shall inform the SJPU or local police. Whether Motionile is "media" or a "studio" is for counsel                             |
| POCSO s.21(1) and (2)                                              | Failing to report: up to 6 months, a fine or both; a person in charge of a company who fails to report regarding a subordinate: up to 1 year and a fine                                                                                          |
| POCSO Rules 2020, Rule 11                                          | Secondary sources only (official text not reachable): report to the SJPU, local police or cybercrime.gov.in; an intermediary hands over the material with its source and the device and platform details. Reportedly G.S.R. 165(E), 9 March 2020 |
| IT Act 2000 s.67B                                                  | Punishment for publishing or transmitting material depicting children in sexually explicit acts in electronic form. The body text could not be fetched; counsel confirms text, penalties and the s.79 safe-harbour interplay                     |
| IT Rules 2021 (as amended 10.02.2026, in force 20.02.2026) 3(1)(d) | Remove or disable within **3 hours** of actual knowledge (court order or reasoned intimation from an authorised officer)                                                                                                                         |
| IT Rules 3(2)(b)                                                   | Complaints about nudity, sexual acts, impersonation or morphed images of the complainant: act within **2 hours**                                                                                                                                 |
| IT Rules 3(1)(j)                                                   | Information or assistance to an authorised agency on order within **72 hours**                                                                                                                                                                   |
| IT Rules 3(3)                                                      | Tools that can create synthetically generated information must prevent SGI that contains child sexual exploitative and abuse material (automated measures), label lawful SGI and keep provenance metadata                                        |

Channels:

- National Cyber Crime Reporting Portal, https://cybercrime.gov.in, section "Report Crime related to Women/ Child" (the site blocked automated checks; confirm the flow by hand).
- The Special Juvenile Police Unit or the local police station.
- Voluntary registration with NCMEC as a non-US electronic service provider is possible (23% of registered ESPs are non-US); whether to register is an open owner decision.

Procedure:

1. The accountable owner reads the restricted review (metadata only) and confirms with counsel that the report goes ahead.
2. File the report through the confirmed channel. Attach only what counsel and the authority ask for: provider request ID, hash, timestamps, account identifiers, IP and device data the platform holds. Never attach the image unless the authority instructs it, and then follow section 4.1.
3. Record the report reference in the review notes and the incident ticket.
4. Resolve the review as `rejected`; keep the account suspended. `legal_hold_until` stays as set or is extended at the authority's request.

## 6. Production without a provider

Until a child-safety provider is configured (`SAFETY_CHILD_SAFETY_PROVIDER=none`), production fails closed:

- every user image upload is refused with `image_uploads_unavailable` (503): avatars, logos, scene images and images inside skills; the web app hides those upload controls;
- `media.uploads_enabled` counts as off whatever its value;
- generation of people is disabled in any case (section 5, POCSO s.2(1)(da)).

Existing avatars uploaded before Phase 13 were never scanned. Whether they stay visible, are hidden until scanned or are removed is an owner decision; announce the change before the deploy.

## 7. Enable a provider

Which provider Motionile uses (Thorn Safer, Hive CSAM Detection, PhotoDNA with Google's Content Safety API) is owner decision 1. Only `hive` has an adapter; `safer` and `photodna` behave as an unavailable scanner until one is built.

For Hive:

1. Sign the Hive enterprise contract and have Hive create a CSAM Detection project. Record the contract and the date in the change ticket.
2. Generate a callback secret of at least 32 random characters.
3. Upload the owner parameters with `infra/scripts/put-parameters.sh` ([secrets-rotation.md](secrets-rotation.md)): `SAFETY_CHILD_SAFETY_PROVIDER=hive`, `SAFETY_HIVE_CSAM_KEY`, `SAFETY_HIVE_CALLBACK_SECRET`.
4. Deploy ([deploy-and-rollback.md](deploy-and-rollback.md)). A deployed service refuses to start with `hive` and a missing key or secret.
5. On staging, upload a benign image and an image from Hive's test hash set (`"hashSet": "test"`), and check that the benign image passes and the test image is recognized as a test match and ignored.
6. Turn `media.uploads_enabled` on in the admin console if it was off.

## 8. Testing

- Never use real material, anywhere, for any reason.
- Unit and integration tests use the fake scanner, keyed by the SHA-256 of fixture bytes generated at test time.
- Provider integration tests use Hive's `"hashSet": "test"` matches.
- Staging checks follow section 7, step 5.

## 9. Items for legal counsel to confirm

1. Whether Motionile is an "intermediary" under the IT Act for generated output as well as for uploads.
2. The current text of IT Act s.67B, its penalties and its interplay with the s.79 safe harbour (official text not fetchable on 2026-11-05).
3. The exact text of POCSO Rules 2020 Rule 11 (G.S.R. 165(E), 9 March 2020), which was read only from secondary sources.
4. Whether an online video tool is "media" or a "studio" under POCSO s.20.
5. Who is the "person in charge" for POCSO s.21(2), and the named reporting owner and backup (section 1).
6. Whether an intermediary's report goes to cybercrime.gov.in, the local police or the SJPU, and what evidence to attach.
7. That the material is never transmitted except as the authority instructs, and how to hand it over when asked.
8. The preservation period under IT Rules 3(1)(g) (180 days or longer) and its interaction with POCSO s.15 (storage only for reporting or evidence).
9. The legal-hold storage design: the write-only prefix described here or a separate Object Lock bucket (owner decision 3).
10. The timelines that apply to Motionile: 3 hours under rule 3(1)(d), 2 hours under 3(2)(b), 36 hours for removal grievances, 72 hours under 3(1)(j), grievance disposal in 7 days.
11. Whether Motionile's narrated explainer output is synthetically generated information under rule 2(1)(wa), whether the exclusion for educational or illustrative material applies, and whether to label every output anyway (recommended; owner decision 9).
12. The user notices required by rule 3(1)(c) (every 3 months, including that some offences are mandatorily reportable) and rule 3(1)(ca) (unlawful SGI may attract penalties).
13. Whether to register voluntarily with NCMEC as a non-US electronic service provider.
14. The MeitY advisory of 09.02.2026 on due diligence by intermediaries including AI platforms.
15. Review of this whole runbook before production launch.
