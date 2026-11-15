# Entity relationship diagrams

One diagram per domain. Columns shown are keys and the columns that define relationships; [`schema.md`](schema.md) has every column. Tables from another domain appear with only their key so the links are visible.

## Identity

```mermaid
erDiagram
    users ||--o{ user_contacts : "has"
    users ||--o| credentials : "has"
    users ||--o{ oauth_identities : "links"
    users ||--o{ sessions : "signs in with"
    sessions |o--o{ sessions : "rotates to"
    users ||--o| mfa_factors : "enrols"
    users ||--o{ mfa_recovery_codes : "holds"
    users ||--o{ user_roles : "is granted"
    roles ||--o{ user_roles : "is granted through"
    users |o--o{ user_roles : "grants"

    users {
        uuid id PK
        text status
        timestamptz deleted_at
    }
    user_contacts {
        uuid id PK
        uuid user_id FK
        text kind
        citext value
        timestamptz verified_at
        boolean is_primary
    }
    credentials {
        uuid user_id PK, FK
        text password_hash
    }
    oauth_identities {
        uuid id PK
        uuid user_id FK
        text provider
        text subject
    }
    sessions {
        uuid id PK
        uuid family_id
        uuid user_id FK
        uuid parent_id FK
        bytea token_hash
        timestamptz mfa_verified_at
    }
    mfa_factors {
        uuid id PK
        uuid user_id FK
        text kind
        timestamptz confirmed_at
    }
    mfa_recovery_codes {
        uuid id PK
        uuid user_id FK
        timestamptz used_at
    }
    roles {
        uuid id PK
        text key
    }
    user_roles {
        uuid user_id PK, FK
        uuid role_id PK, FK
        uuid granted_by FK
    }
```

## Platform

```mermaid
erDiagram
    users |o--o{ audit_log : "acts in"
    users |o--o{ idempotency_records : "sends"
    roles ||--o{ role_permissions : "has"
    permissions ||--o{ role_permissions : "is granted by"
    users ||--o| user_preferences : "has"
    voices |o--o{ user_preferences : "is default in"
    users |o--o{ system_settings : "updates"
    users |o--o{ feature_flags : "updates"

    audit_log {
        uuid id PK
        uuid actor_user_id FK
        text actor_type
        text action
        text target_type
        text target_id
    }
    idempotency_records {
        uuid id PK
        text scope
        uuid user_id FK
        text key
        text status
    }
    permissions {
        uuid id PK
        text key
    }
    role_permissions {
        uuid role_id PK, FK
        uuid permission_id PK, FK
    }
    user_preferences {
        uuid user_id PK, FK
        uuid default_voice_id FK
    }
    system_settings {
        text key PK
        uuid updated_by FK
    }
    feature_flags {
        text key PK
        uuid updated_by FK
    }
    users {
        uuid id PK
    }
    roles {
        uuid id PK
    }
    voices {
        uuid id PK
    }
```

## Catalog and media

```mermaid
erDiagram
    categories |o--o{ categories : "parent of"
    categories ||--o{ topics : "contains"
    users |o--o{ assets : "owns"
    users |o--o{ voices : "clones"
    assets |o--o{ voices : "previews"
    voices ||--o| voice_consents : "is consented by"
    users ||--o{ voice_consents : "gives"
    assets ||--o{ voice_consents : "records consent in"
    users ||--o{ renders : "owns"
    assets ||--o{ renders : "is composition of"
    renders ||--o{ renditions : "renders as"
    assets |o--o{ renditions : "stores"
    assets ||--o{ tts_cache : "holds audio of"
    assets ||--o{ music_tracks : "holds audio of"
    users |o--o{ music_tracks : "uploads"
    jobs |o--o| renders : "is rendered by"
    jobs ||--o{ share_links : "is shared by"
    renditions ||--o{ share_links : "is served by"
    users |o--o{ share_links : "blocks"
    moderation_events |o--o{ assets : "clears"

    categories {
        uuid id PK
        uuid parent_id FK
        text level
        text slug
    }
    topics {
        uuid id PK
        uuid category_id FK
        text slug
    }
    catalog_slug_history {
        uuid id PK
        text entity_type
        uuid entity_id
        text old_path
    }
    assets {
        uuid id PK
        uuid owner_user_id FK
        uuid moderation_event_id FK
        text kind
        text storage_key
        text provenance_source
    }
    voices {
        uuid id PK
        uuid owner_user_id FK
        uuid preview_asset_id FK
        text provider
        text provider_voice_id
    }
    voice_consents {
        uuid id PK
        uuid voice_id FK
        uuid user_id FK
        uuid consent_asset_id FK
    }
    renders {
        uuid id PK
        uuid owner_user_id FK
        uuid composition_asset_id FK
        text source
        text status
    }
    renditions {
        uuid id PK
        uuid render_id FK
        uuid asset_id FK
        text aspect
        text c2pa_status
    }
    tts_cache {
        uuid id PK
        uuid audio_asset_id FK
        bytea content_hash
    }
    music_tracks {
        uuid id PK
        uuid audio_asset_id FK
        uuid created_by_user_id FK
        text license_name
    }
    share_links {
        uuid id PK
        uuid job_id FK
        uuid rendition_id FK
        text slug
        uuid blocked_by FK
    }
    users {
        uuid id PK
    }
    jobs {
        uuid id PK
        uuid render_id FK
    }
    moderation_events {
        uuid id PK
    }
```

## Generation

```mermaid
erDiagram
    users ||--o{ jobs : "requests"
    topics |o--o{ jobs : "seeds"
    jobs |o--o{ jobs : "is revised by"
    renders |o--o| jobs : "renders"
    jobs ||--o{ storyboards : "plans with"
    users |o--o{ storyboards : "approves"
    storyboards ||--o{ scenes : "contains"
    assets |o--o{ scenes : "voices"
    assets |o--o{ scenes : "animates"
    jobs ||--o{ job_events : "emits"
    jobs ||--o{ job_skills : "uses"
    skill_versions ||--o{ job_skills : "is used by"
    jobs ||--o{ job_feedback : "is rated by"
    users ||--o{ job_feedback : "writes"
    jobs ||--o{ job_memories : "recalls"
    memories ||--o{ job_memories : "is recalled by"
    jobs ||--o{ job_sources : "cites"
    rag_sources |o--o{ job_sources : "is cited by"
    brand_profiles |o--o{ jobs : "brands"
    scenes ||--o{ scene_media : "illustrates with"
    users ||--o{ scene_media : "owns"
    assets |o--o{ scene_media : "is image of"
    assets |o--o{ scene_media : "is frame sequence of"

    jobs {
        uuid id PK
        uuid user_id FK
        uuid topic_id FK
        uuid parent_job_id FK
        uuid render_id FK
        uuid brand_profile_id FK
        text source
        text status
        text ai_disclosure
        jsonb reports
    }
    storyboards {
        uuid id PK
        uuid job_id FK
        integer version
        text origin
        uuid approved_by FK
    }
    scenes {
        uuid id PK
        uuid storyboard_id FK
        text scene_key
        integer position
        boolean is_fallback
        jsonb module
        uuid audio_asset_id FK
        uuid html_asset_id FK
    }
    job_events {
        uuid id PK
        uuid job_id FK
        text type
    }
    job_skills {
        uuid job_id PK, FK
        uuid skill_version_id PK, FK
        text selection
    }
    job_feedback {
        uuid id PK
        uuid job_id FK
        uuid user_id FK
        smallint rating
        text[] tags
    }
    job_memories {
        uuid job_id PK, FK
        uuid memory_id PK, FK
    }
    job_sources {
        uuid id PK
        uuid job_id FK
        uuid source_id FK
        text kind
        integer position
    }
    scene_media {
        uuid id PK
        uuid scene_id FK
        uuid user_id FK
        text request_key
        text source
        text status
        uuid asset_id FK
        uuid sequence_asset_id FK
    }
    brand_profiles {
        uuid id PK
    }
    users {
        uuid id PK
    }
    topics {
        uuid id PK
    }
    assets {
        uuid id PK
    }
    renders {
        uuid id PK
    }
    skill_versions {
        uuid id PK
    }
    memories {
        uuid id PK
    }
    rag_sources {
        uuid id PK
    }
```

`job_skills`, `job_feedback`, `job_memories` and `job_sources` belong to Phase 10: they record the skill versions, memories and sources a job used and the user's rating of it. `scene_media` belongs to Phase 13: one row per media request of an approved `storyboard@3` scene, so the media node resumes instead of generating twice; its asset references are deferred `NO ACTION` keys. A job's credit reservation is `credit_reservations` with `ref_type = 'job'` and `ref_id` equal to the job ID, without a foreign key.

## AI configuration and skills

```mermaid
erDiagram
    prompt_templates ||--o{ prompt_versions : "versions"
    prompt_versions |o--o| prompt_templates : "is active in"
    users |o--o{ prompt_versions : "authors"
    users |o--o{ eval_runs : "starts"
    prompt_versions }o--o{ eval_runs : "is covered by"
    users |o--o{ skills : "owns"
    skills ||--o{ skill_versions : "versions"
    skill_versions |o--o| skills : "is current in"
    users |o--o{ skill_versions : "authors"
    users |o--o{ skill_versions : "overrides"
    users |o--o{ skill_versions : "reviews the public summary of"
    skill_versions ||--o{ skill_files : "packages"
    assets ||--o{ skill_files : "stores"
    skill_versions ||--o| skill_embeddings : "is embedded as"

    prompt_templates {
        uuid id PK
        text key
        uuid active_version_id FK
    }
    prompt_versions {
        uuid id PK
        uuid template_id FK
        integer version
        text eval_status
        uuid created_by FK
    }
    eval_runs {
        uuid id PK
        text suite
        uuid[] prompt_version_ids
        text status
        boolean passed
        text trigger
        uuid created_by FK
    }
    skills {
        uuid id PK
        uuid owner_user_id FK
        text slug
        text layer
        uuid current_version_id FK
        timestamptz deleted_at
    }
    skill_versions {
        uuid id PK
        uuid skill_id FK
        integer version
        text layer
        text scan_status
        uuid created_by FK
        uuid overridden_by FK
        uuid public_summary_reviewed_by FK
    }
    skill_files {
        uuid id PK
        uuid skill_version_id FK
        uuid asset_id FK
        text path
    }
    skill_embeddings {
        uuid skill_version_id PK, FK
        vector embedding
        text model
    }
    users {
        uuid id PK
    }
    assets {
        uuid id PK
    }
```

`eval_runs.prompt_version_ids` is an array without a foreign key; the relation to `prompt_versions` is resolved with `@>` and kept when a version is removed. System skills have a null `owner_user_id`; Phase 10 adds user-owned skills on the same tables.

## Memory and RAG

```mermaid
erDiagram
    users ||--o{ memories : "remembers"
    users ||--o{ rag_sources : "adds"
    jobs |o--o{ rag_sources : "searches for"
    assets |o--o{ rag_sources : "stores"
    rag_sources ||--o{ rag_chunks : "is split into"
    users ||--o{ rag_chunks : "owns"

    memories {
        uuid id PK
        uuid user_id FK
        text kind
        text status
        vector embedding
        text model
    }
    rag_sources {
        uuid id PK
        uuid user_id FK
        uuid job_id FK
        uuid asset_id FK
        text kind
        text status
        timestamptz expires_at
    }
    rag_chunks {
        uuid id PK
        uuid source_id FK
        uuid user_id FK
        integer position
        boolean flagged
        tsvector content_tsv
        vector embedding
        text model
    }
    users {
        uuid id PK
    }
    jobs {
        uuid id PK
    }
    assets {
        uuid id PK
    }
```

`memories` belongs to the `memory` module; `rag_sources` and `rag_chunks` belong to the `knowledge` module. `rag_sources.job_id` is set exactly for `web` sources, which belong to one job and are deleted with it or when `expires_at` passes. The job-side records (`job_memories`, `job_sources`, `job_feedback`, `job_skills`) are drawn under Generation.

## Billing

```mermaid
erDiagram
    users ||--o| billing_customers : "is"
    products ||--o{ orders : "is bought in"
    products |o--o{ products : "supersedes"
    users ||--o{ orders : "places"
    subscriptions |o--o{ orders : "starts with"
    orders |o--o{ payments : "is paid by"
    subscriptions |o--o{ payments : "renews with"
    users ||--o{ payments : "makes"
    users ||--o{ subscriptions : "holds"
    products ||--o{ subscriptions : "plans"
    products |o--o{ subscriptions : "changes to"
    payments ||--o{ refunds : "is refunded by"
    users |o--o{ refunds : "initiates"

    products {
        uuid id PK
        text code
        text kind
        text plan_key
        bigint price_paise
        uuid supersedes_product_id FK
    }
    billing_customers {
        uuid user_id PK, FK
        text razorpay_customer_id
    }
    orders {
        uuid id PK
        uuid user_id FK
        uuid product_id FK
        uuid subscription_id FK
        text status
    }
    payments {
        uuid id PK
        uuid order_id FK
        uuid subscription_id FK
        uuid user_id FK
        text status
        bigint credits_granted
    }
    subscriptions {
        uuid id PK
        uuid user_id FK
        uuid product_id FK
        uuid pending_product_id FK
        text status
    }
    refunds {
        uuid id PK
        uuid payment_id FK
        uuid initiated_by FK
        text status
    }
    webhook_events {
        uuid id PK
        text provider
        text event_id
        text status
    }
    billing_reconciliation_runs {
        uuid id PK
        text type
        text status
        text report_storage_key
    }
    users {
        uuid id PK
    }
```

`webhook_events` and `billing_reconciliation_runs` have no foreign keys: events are stored before they are matched to any row, and a run describes a window rather than a row.

## Credits

```mermaid
erDiagram
    users ||--o| credit_wallets : "has"
    users ||--o{ credit_lots : "owns"
    users ||--o{ credit_reservations : "holds"
    users ||--o{ credit_ledger : "is credited in"
    users ||--o{ usage_records : "incurs"
    jobs |o--o{ usage_records : "costs"
    publications |o--o{ usage_records : "costs"

    credit_wallets {
        uuid user_id PK, FK
        bigint balance
        bigint reserved
    }
    credit_lots {
        uuid id PK
        uuid user_id FK
        text source
        bigint amount
        bigint remaining
        timestamptz expires_at
        text ref_type
        uuid ref_id
    }
    credit_reservations {
        uuid id PK
        uuid user_id FK
        bigint amount
        text status
        text ref_type
        uuid ref_id
    }
    credit_ledger {
        uuid id PK
        uuid user_id FK
        bigint delta
        bigint reserved_delta
        text idempotency_key
    }
    usage_records {
        uuid id PK
        uuid user_id FK
        uuid job_id FK
        uuid publication_id FK
    }
    users {
        uuid id PK
    }
    jobs {
        uuid id PK
    }
    publications {
        uuid id PK
    }
```

`credit_lots.ref_id` and `credit_ledger.ref_id` point at a payment, refund, reservation, lot or admin action by type, without a foreign key, so the ledger never blocks a purge of the thing it describes.

## Publishing

```mermaid
erDiagram
    users ||--o{ connected_accounts : "connects"
    platform_specs ||--o{ connected_accounts : "describes"
    connected_accounts ||--o| account_credentials : "authenticates with"
    users ||--o{ publications : "publishes"
    jobs ||--o{ publications : "is published in"
    publications ||--o{ publication_targets : "targets"
    connected_accounts ||--o{ publication_targets : "posts to"
    platform_specs ||--o{ publication_targets : "constrains"
    renditions ||--o{ publication_targets : "is uploaded as"

    platform_specs {
        text platform PK
        text kind
        text content_kind
        text counting_method
        integer version
    }
    connected_accounts {
        uuid id PK
        uuid user_id FK
        text platform FK
        text external_account_id
        text account_type
        text status
        timestamptz token_expires_at
    }
    account_credentials {
        uuid connected_account_id PK, FK
        bytea ciphertext
        bytea nonce
        integer key_version
    }
    publications {
        uuid id PK
        uuid user_id FK
        uuid job_id FK
        text timezone
        text status
        timestamptz scheduled_at
    }
    publication_targets {
        uuid id PK
        uuid publication_id FK
        uuid connected_account_id FK
        text platform FK
        text aspect
        uuid rendition_id FK
        uuid[] depends_on
        jsonb state
        text status
        text error_class
        timestamptz unknown_since
        bigint credits_reserved
        uuid reservation_id
    }
    users {
        uuid id PK
    }
    jobs {
        uuid id PK
    }
    renditions {
        uuid id PK
    }
```

## Integrations

```mermaid
erDiagram
    users ||--o{ api_keys : "creates"
    users |o--o{ mcp_clients : "creates manually"
    users |o--o{ mcp_clients : "blocks"
    users ||--o{ mcp_grants : "authorizes"
    mcp_clients ||--o{ mcp_grants : "receives"
    mcp_grants ||--o{ mcp_refresh_tokens : "issues"
    mcp_refresh_tokens |o--o{ mcp_refresh_tokens : "rotates to"
    users ||--o{ integration_usage : "spends through"
    mcp_grants |o--o{ integration_usage : "spends"
    api_keys |o--o{ integration_usage : "spends"

    api_keys {
        uuid id PK
        uuid user_id FK
        text prefix
        bytea key_hash
        text[] scopes
        bigint daily_credit_limit
    }
    mcp_clients {
        uuid id PK
        text client_id
        text registration_type
        text token_endpoint_auth_method
        uuid blocked_by FK
        uuid created_by FK
    }
    mcp_grants {
        uuid id PK
        uuid user_id FK
        uuid client_id FK
        text[] scopes
        text resource
        bigint daily_credit_limit
    }
    mcp_refresh_tokens {
        uuid id PK
        uuid grant_id FK
        uuid parent_id FK
        bytea token_hash
    }
    integration_usage {
        uuid id PK
        uuid user_id FK
        uuid mcp_grant_id FK
        uuid api_key_id FK
        text reference_type
        uuid reference_id
        text status
    }
    users {
        uuid id PK
    }
```

`integration_usage.reference_id` points at a job or a publication by `reference_type`, without a foreign key, like the credit reservation it mirrors. Exactly one of `mcp_grant_id` and `api_key_id` is set.

## Trust, support and consent

```mermaid
erDiagram
    users ||--o{ content_reports : "owns reported content of"
    users |o--o{ content_reports : "reports"
    users |o--o{ content_reports : "handles"
    share_links |o--o{ content_reports : "is reported in"
    jobs |o--o{ content_reports : "is reported in"
    voices |o--o{ content_reports : "is reported in"
    users |o--o{ email_suppressions : "adds"
    users |o--o{ contact_messages : "sends"
    users |o--o{ contact_messages : "handles"
    users ||--o{ user_consents : "accepts"

    content_reports {
        uuid id PK
        text subject_type
        uuid share_link_id FK
        uuid job_id FK
        uuid voice_id FK
        uuid subject_user_id FK
        uuid reporter_id FK
        uuid handled_by FK
        text status
    }
    email_suppressions {
        uuid id PK
        citext email
        text reason
        uuid created_by FK
    }
    contact_messages {
        uuid id PK
        uuid user_id FK
        uuid handled_by FK
        text status
    }
    user_consents {
        uuid id PK
        uuid user_id FK
        text document
        text version
    }
    users {
        uuid id PK
    }
    share_links {
        uuid id PK
    }
    jobs {
        uuid id PK
    }
    voices {
        uuid id PK
    }
```

## Safety

```mermaid
erDiagram
    users |o--o{ moderation_events : "is checked in"
    jobs |o--o{ moderation_events : "is checked in"
    moderation_events ||--o| safety_reviews : "opens"
    users |o--o{ safety_reviews : "is reviewed in"
    jobs |o--o{ safety_reviews : "is held by"
    users |o--o{ safety_reviews : "resolves"
    moderation_events |o--o{ assets : "clears"

    moderation_events {
        uuid id PK
        uuid user_id FK
        uuid job_id FK
        text subject_type
        uuid subject_id
        text check_type
        text decision
        bytea content_sha256
    }
    safety_reviews {
        uuid id PK
        uuid event_id FK
        uuid user_id FK
        uuid job_id FK
        uuid reviewer_id FK
        text status
        boolean is_restricted
        timestamptz legal_hold_until
    }
    users {
        uuid id PK
    }
    jobs {
        uuid id PK
    }
    assets {
        uuid id PK
        uuid moderation_event_id FK
    }
```

`moderation_events` is append-only. `subject_id` points at the row the subject lives in (a memory, a chunk, an asset, a report); it has no foreign key because the subject types span many tables.

## Brand

```mermaid
erDiagram
    users ||--o{ brand_profiles : "owns"
    brand_fonts ||--o{ brand_profiles : "sets headings of"
    brand_fonts ||--o{ brand_profiles : "sets body text of"
    assets |o--o{ brand_profiles : "is logo of"
    brand_profiles |o--o{ jobs : "brands"

    brand_fonts {
        text key PK
        text family
        text category
        text[] scripts
        boolean is_enabled
    }
    brand_profiles {
        uuid id PK
        uuid user_id FK
        text name
        boolean is_default
        text heading_font FK
        text body_font FK
        uuid logo_asset_id FK
    }
    users {
        uuid id PK
    }
    assets {
        uuid id PK
    }
    jobs {
        uuid id PK
        uuid brand_profile_id FK
    }
```

## Runtime assets

```mermaid
erDiagram
    users |o--o{ runtime_assets : "uploads"

    runtime_assets {
        uuid id PK
        text kind
        text slug UK
        text storage_key
        bytea sha256
        text licence
        boolean attribution_required
        boolean enabled
        uuid created_by FK
    }
    users {
        uuid id PK
    }
```
