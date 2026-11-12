# Content credentials

How Motionile signs every rendition and poster with a C2PA manifest, where the signing key and certificates live, how to get and rotate a production certificate and how to verify the result. Design background: [ADR 0074](../adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md), [publishing.md](../publishing.md) (disclosure mapping) and [render.md](../render.md) (the finalize stage). Facts below were verified on 2026-11-05 against the sources in section 9.

Placeholders:

| Placeholder | Meaning                                                                                         |
| ----------- | ----------------------------------------------------------------------------------------------- |
| `<ENV>`     | `staging` or `production`                                                                       |
| `<REGION>`  | AWS region of the environment                                                                   |
| `<KEY_ARN>` | Value of the `PROVENANCE_KMS_KEY_ARN` parameter, or `alias/motionile-<ENV>-content-credentials` |

## 1. How signing works

- The render worker signs each rendition MP4 and each poster once, in the `finalizing` stage, with `c2pa-python==0.38.0`, and checkpoints the signed object so a retried task never signs twice (signatures are not byte-deterministic).
- The signer is `Signer.from_callback` with ES256. In staging and production the callback hashes the bytes with SHA-256 and calls AWS KMS `Sign` with `MessageType=DIGEST` and `ECDSA_SHA_256` on an asymmetric key (`ECC_NIST_P256`, `SIGN_VERIFY`). The private key never leaves KMS.
- After signing, the pipeline reads the file back and checks the manifest: the signature validates, the hash binding matches, `c2pa.created` carries the expected digital source type, and in production the timestamp validates. The result is stored on the rendition as `c2pa_status` (`unsigned`, `verified`, `failed`) and `c2pa_trust` (`trusted`, `untrusted`).
- The manifest never contains prompts, system text or personal data.

| Item                           | Where                                                                                                       |
| ------------------------------ | ----------------------------------------------------------------------------------------------------------- |
| KMS key                        | `infra/aws`, alias `alias/motionile-<ENV>-content-credentials`, `ECC_NIST_P256`                             |
| Who may sign                   | The instance role, only `kms:Sign` with `ECDSA_SHA_256` and `MessageType` `DIGEST`, plus `kms:GetPublicKey` |
| `PROVENANCE_KMS_KEY_ARN`       | `infra` parameter written by OpenTofu                                                                       |
| `PROVENANCE_SIGNER`            | `infra` parameter, `kms`                                                                                    |
| `PROVENANCE_CERT_CHAIN_PEM`    | `owner` parameter: leaf first, then intermediates, no root                                                  |
| `PROVENANCE_TSA_URL`           | `owner` parameter: the CA's trust-listed RFC 3161 endpoint                                                  |
| `PROVENANCE_TRUST_ANCHORS_PEM` | `owner` parameter: roots the round-trip check trusts (the private CA root until conformance)                |
| Delivery to the worker         | `worker-render` does not read the env file; `compose.prod.yml` passes the `PROVENANCE_*` values explicitly  |

PEM parameters are stored on one line with `\n` escapes, because `render-env.sh` refuses multi-line values:

```sh
awk 'BEGIN { ORS = "\\n" } { print }' chain.pem > chain.escaped
```

Upload owner parameters with `infra/scripts/put-parameters.sh` ([secrets-rotation.md](secrets-rotation.md)) and redeploy. A render worker in a deployed environment refuses to start without `PROVENANCE_SIGNER=kms`, the key ARN and the chain.

## 2. Certificate profile

C2PA 2.5 section 13.5.1 and the CAI signing guide require:

| Field                    | Value                                                                                                                                                                                                         |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Key                      | EC P-256 (`prime256v1`), matching ES256                                                                                                                                                                       |
| Version                  | X.509 v3                                                                                                                                                                                                      |
| Basic Constraints (leaf) | `CA:FALSE`; `keyCertSign` not asserted                                                                                                                                                                        |
| Key Usage                | Present, critical, `digitalSignature`                                                                                                                                                                         |
| Extended Key Usage       | Present and non-empty: `c2pa-kp-claimSigning` (1.3.6.1.4.1.62558.2.1), plus `emailProtection` (1.3.6.1.5.5.7.3.4) or `documentSigning` (1.3.6.1.5.5.7.3.36) for older validators; never `anyExtendedKeyUsage` |
| Subject                  | Includes `O = Motionile` so verifiers show the organisation                                                                                                                                                   |
| Key identifiers          | Authority Key Identifier on non-self-signed certificates; Subject Key Identifier recommended                                                                                                                  |
| Revocation               | OCSP, never CRLs                                                                                                                                                                                              |

The SDK refuses a self-signed leaf ("the certificate is invalid"), so even development uses a root, an intermediate and a leaf.

## 3. Development and CI

- Tests build the chain in memory with `cryptography` (leaf valid 7 days). No key or certificate is committed; gitleaks stays clean.
- Local development may generate a chain with openssl into a directory that git ignores, then set `PROVENANCE_SIGNER=local`, `PROVENANCE_LOCAL_PRIVATE_KEY_PEM` (the leaf key), `PROVENANCE_CERT_CHAIN_PEM` (leaf then intermediate) and `PROVENANCE_TRUST_ANCHORS_PEM` (the root). In Git Bash on Windows prefix the `-subj` commands with `MSYS_NO_PATHCONV=1`.

```sh
cat > c2pa-dev.cnf <<'EOF'
[req]
distinguished_name = dn
prompt = no
[dn]
O = Motionile Dev
CN = Motionile Dev Root CA
[v3_root]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
[v3_intermediate]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign, digitalSignature
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
[v3_signer]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, nonRepudiation
extendedKeyUsage = critical, 1.3.6.1.4.1.62558.2.1, emailProtection, 1.3.6.1.5.5.7.3.36
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
EOF
openssl req -x509 -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout root.key -out root.pem -days 3650 -sha256 -config c2pa-dev.cnf -extensions v3_root -subj "/O=Motionile Dev/CN=Motionile Dev Root CA"
openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout int.key -out int.csr -subj "/O=Motionile Dev/CN=Motionile Dev Intermediate CA"
openssl x509 -req -in int.csr -CA root.pem -CAkey root.key -CAcreateserial -out int.pem -days 1825 -sha256 -extfile c2pa-dev.cnf -extensions v3_intermediate
openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout signer.key -out signer.csr -subj "/O=Motionile Dev/OU=FOR TESTING ONLY/CN=Motionile Dev Claim Signer"
openssl x509 -req -in signer.csr -CA int.pem -CAkey int.key -CAcreateserial -out signer.pem -days 365 -sha256 -extfile c2pa-dev.cnf -extensions v3_signer
cat signer.pem int.pem > chain.pem
openssl verify -CAfile root.pem -untrusted int.pem signer.pem
```

- Dev and CI use no timestamp authority, so tests stay offline.
- Expected validation: `Trusted` when the root is a trust anchor, otherwise `Valid` with `signingCredential.untrusted`.

## 4. Staging and production before conformance

A certificate on the C2PA Trust List can only be issued to a product that passed the C2PA Conformance Programme. Until then Motionile signs with a private CA (owner decision 5):

1. Create a private root and intermediate offline, as in section 3 but with `O = Motionile` and without `FOR TESTING ONLY`. Keep the root key offline, never on the instance and never in SSM.
2. Create a CSR for the KMS key (section 6) and issue the leaf from the intermediate with the `v3_signer` extensions.
3. Store the chain (leaf, intermediate) as `PROVENANCE_CERT_CHAIN_PEM` and the private root as `PROVENANCE_TRUST_ANCHORS_PEM`.

Manifests are then `Valid` with `signingCredential.untrusted`; the public verifiers show an unrecognised issuer. Platforms that read the digital source type still apply their AI labels.

## 5. Production certificate through conformance

1. Submit the Expression of Interest at https://c2pa.org/conformance/ (contact conformance@c2pa.org). Fees are not published.
2. Sign the C2PA legal agreement and submit the evidence and the security architecture template (Generator Product Security Requirements, Appendix C). Choose assurance level 1 or 2.
3. With the conformance record ID, buy a claim-signing certificate from a CA on the trust list. Prices seen on 2026-11-05: SSL.com free tier (one Level 1 certificate for 1 year, 2,500 timestamps per year, needs the conformance record ID), SSL.com Premium $500 per Level 1 certificate (10,000 timestamps per year); DigiCert, Tauth Labs and Trufo by quote.
4. Create the CSR for the KMS key (section 6), have the CA issue the leaf, and install the chain the CA returns as `PROVENANCE_CERT_CHAIN_PEM`. Set `PROVENANCE_TRUST_ANCHORS_PEM` to the C2PA Trust List roots (https://github.com/c2pa-org/conformance-public/blob/main/trust-list/C2PA-TRUST-LIST.pem) or the CA's root.
5. Set `PROVENANCE_TSA_URL` to the CA's timestamp endpoint that is on the C2PA TSA Trust List. A public responder off that list (for example `http://timestamp.digicert.com`) validates mechanically but reports `timeStamp.untrusted`.
6. Deploy and verify (section 8).

## 6. Create a CSR for the KMS key

A CSR proves possession of the private key, so it must be signed by the KMS key itself. The instance role cannot be used for this: it may only sign SHA-256 digests for the render worker.

1. Use an administrator session with `kms:Sign` and `kms:GetPublicKey` on `<KEY_ARN>` (the key policy lets account administrators do this through IAM).
2. Download the public key: `aws kms get-public-key --region <REGION> --key-id <KEY_ARN> --query PublicKey --output text | base64 -d > public.der`.
3. Build the CSR's to-be-signed bytes (subject `O = Motionile`, the public key, the requested extensions), hash them with SHA-256, sign the digest with `aws kms sign --message-type DIGEST --signing-algorithm ECDSA_SHA_256`, and assemble the signed CSR. The exact tool is an operator choice (for example a PKCS#11 bridge for KMS used with `openssl req`, or a short script that assembles the CSR); record the tool and its version in the change ticket.
4. Check it: `openssl req -in motionile.csr -noout -verify -text` must print `verify OK` and the expected subject and key.

## 7. Rotation

The `signing-certificate-expiry` alarm fires 30 days before the leaf expires ([alarms.md](alarms.md#signing-certificate-expiry)). `SigningCertificateDaysLeft` is emitted after every signed render and hourly by `media.report_signing_certificate_expiry` on the `render` queue (no network call; an unconfigured signer logs `media.provenance_signer_unconfigured` and skips).

- **New certificate, same key:** create a new CSR (section 6), get the new leaf, replace `PROVENANCE_CERT_CHAIN_PEM`, deploy, verify.
- **New key** (compromise, algorithm change or CA requirement): add a second key through OpenTofu, issue a certificate for it, switch `PROVENANCE_KMS_KEY_ARN` and the chain together, deploy, verify, then schedule the old key for deletion only after no render can still be using it. KMS does not rotate asymmetric keys automatically.
- **Old videos stay valid** after a certificate expires only if they carry a trusted timestamp; without one, validators report `claimSignature.outsideValidity`. This is why production needs a TSA.
- Never re-sign published renditions; they keep the manifest they were published with.

## 8. Verification

- **In the pipeline:** every signed output is read back; a failure fails the stage with `provenance_failed` and the rendition records `c2pa_status = failed`. A retried render reuses the checkpointed signed object: signed files and a sidecar are stored under `work/renders/<renderId>/signed/` (`<aspect>.mp4`, `poster-<aspect>.webp`, `poster-<aspect>.jpg`, `<aspect>.json`) and the stage checkpoint records `signed.<aspect> = {key, manifestSha256, certSerial}`.
- **What the manifest holds:** claim generator `Motionile` with the release version, `c2pa.actions.v2` with `allActionsIncluded`, `c2pa.created` with `compositeSynthetic` first, one `c2pa.placed` per scene media, stock or music ingredient (generated images carry `trainedAlgorithmicMedia` on the action) and `com.motionile.disclosure {aiDisclosure}`. Ingredient metadata is limited to asset, track, provider, model, stock, licence and attribution fields; prompts are refused by code. The disclosure in the manifest is derived from the same scene media provenance and cloned-voice flag as `jobs.ai_disclosure`.
- **Trust in production:** without `PROVENANCE_TRUST_ANCHORS_PEM` renditions verify as `Valid` with `c2pa_trust = untrusted` and the stage still passes. Set the anchors on every deployed render worker, and set `PROVENANCE_TSA_URL` only to the CA's trust-listed TSA, because a TSA turns on the `timeStamp.validated` requirement.
- **With c2patool** (`c2patool-v0.27.22`, https://github.com/contentauth/c2pa-rs/releases):

  ```sh
  c2patool video.mp4 trust --trust_anchors trust-anchors.pem
  ```

  Expected: validation state `Trusted` with `signingCredential.trusted` (production with a conformant certificate), or `Valid` with only `signingCredential.untrusted` (private CA), and the `c2pa.created` action with the expected `digitalSourceType`.

- **Public verifiers:** https://verify.contentauthenticity.org currently uses the interim trust list, and https://inspect.cr shows "The Content Credential issuer couldn't be recognized." for private and test certificates. Use them for the acceptance check on staging (a branded promo verifies as signed).
- **Rendition state:**

  ```sql
  SELECT c2pa_status, c2pa_trust, count(*)
  FROM renditions
  WHERE created_at > now() - interval '1 day'
  GROUP BY 1, 2;
  ```

  Expected: no `failed` and no new `unsigned` rows in production; `untrusted` while the private CA is in use.

## 9. Failure handling

| Symptom                                                  | Likely cause                                                                               | Action                                                                                                                                                                                                                                                          |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Renders fail with `provenance_failed`                    | The chain does not match the key, the anchors do not contain the chain's root, TSA timeout | Check that `PROVENANCE_CERT_CHAIN_PEM` has the leaf first, is not self-signed and carries the EKU `1.3.6.1.4.1.62558.2.1`; compare the chain's public key with `get-public-key`; check that `PROVENANCE_TRUST_ANCHORS_PEM` contains its root; check the TSA URL |
| Renders retry and do not fail                            | KMS outage or throttling                                                                   | A KMS error is not a failure code: the task retries. Check the KMS error code in the `worker-render` logs and the KMS service health                                                                                                                            |
| Render worker does not start                             | `PROVENANCE_*` missing or invalid                                                          | `compose.sh logs worker-render`; fix the parameter, redeploy                                                                                                                                                                                                    |
| `c2pa_trust = untrusted` in production after conformance | Trust anchors not updated                                                                  | Set `PROVENANCE_TRUST_ANCHORS_PEM` to the trust list roots                                                                                                                                                                                                      |
| Validators report `timeStamp.untrusted`                  | TSA not on the C2PA TSA Trust List                                                         | Switch to the CA's trust-listed TSA                                                                                                                                                                                                                             |

The TSA call is made by the native C2PA library, outside `SafeHttpClient`; it only ever contacts the configured `PROVENANCE_TSA_URL` ([ADR 0074](../adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md)).

Sources (verified 2026-11-05): https://github.com/contentauth/c2pa-python, https://spec.c2pa.org/specifications/specifications/2.5/specs/C2PA_Specification.html, https://opensource.contentauthenticity.org/docs/signing/get-cert, https://opensource.contentauthenticity.org/docs/signing/test-certs, https://opensource.contentauthenticity.org/docs/conformance/trust-lists, https://opensource.contentauthenticity.org/docs/conformance/, https://www.ssl.com/products/content-authenticity/content-credentials/c2pa/, https://docs.aws.amazon.com/kms/latest/APIReference/API_Sign.html, https://opensource.contentauthenticity.org/docs/c2patool/docs/usage/.
