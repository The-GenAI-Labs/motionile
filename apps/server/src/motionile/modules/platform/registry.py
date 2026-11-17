import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from pydantic import ValidationError

from motionile.core.config import AppEnv, get_settings
from motionile.engine.ai.llm.routing import DEFAULT_ROUTING_JSON, parse_routing
from motionile.engine.safety import (
    CHECKS_NEVER_RELAXED_IN_PRODUCTION,
    DEFAULT_FAIL_CLOSED,
    DEFAULT_INJECTION_MODEL,
    DEFAULT_MODERATION_THRESHOLDS,
    INJECTION_MODEL_IDS,
    FailClosedSwitches,
    ModerationThresholds,
    fail_closed_json,
    thresholds_json,
)

type SettingValue = bool | int | str | list[str]

VOICE_CONSENT_STATEMENT = (
    "I confirm that the voice I am submitting is my own. "
    "I consent to Motionile creating a synthetic copy of my voice through its voice provider "
    "so that it can narrate videos made with my account. "
    "I will not use this voice to impersonate any other person, and I will not submit recordings of anyone else. "
    "I understand that I can delete this voice at any time, which removes the copy from the provider "
    "and my recordings from Motionile."
)


PUBLISHING_PLATFORMS = (
    "youtube",
    "blogger",
    "linkedin",
    "instagram",
    "facebook",
    "threads",
    "x",
    "tiktok",
    "devto",
    "hashnode",
    "wordpress",
    "ghost",
)
DEFAULT_PUBLISHING_CREDITS = {"x": 2}


DOMAIN_PATTERN = r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"


def check_model_routing(value: str) -> None:
    try:
        parse_routing(value)
    except ValidationError as error:
        raise ValueError("Setting is not a valid model routing document") from error


def check_moderation_thresholds(value: str) -> None:
    try:
        ModerationThresholds.model_validate_json(value)
    except ValidationError as error:
        raise ValueError("Setting is not a valid moderation threshold document") from error


def check_fail_closed_for(value: str, environment: AppEnv) -> None:
    try:
        switches = FailClosedSwitches.model_validate_json(value)
    except ValidationError as error:
        raise ValueError("Setting is not a valid fail-closed document") from error
    if environment is AppEnv.PRODUCTION and switches.relaxed() & CHECKS_NEVER_RELAXED_IN_PRODUCTION:
        raise ValueError("Child-safety and malware checks always fail closed in production")


def check_fail_closed(value: str) -> None:
    check_fail_closed_for(value, get_settings().app.env)


@dataclass(frozen=True)
class SettingDefinition:
    key: str
    schema: dict[str, object]
    default: SettingValue
    description: str
    public: bool
    check: Callable[[str], None] | None = None


def publishing_credit_definitions() -> tuple[SettingDefinition, ...]:
    return tuple(
        SettingDefinition(
            f"publishing.credits.{platform}",
            {"type": "integer", "minimum": 0, "maximum": 10000},
            DEFAULT_PUBLISHING_CREDITS.get(platform, 0),
            f"Credits charged for publishing one video or article to {platform}",
            True,
        )
        for platform in PUBLISHING_PLATFORMS
    )


EMAIL_OR_EMPTY_PATTERN = r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$"
VERSION_LABEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
LEGAL_DOCUMENTS_VERSION = "2026-11-04"


def launch_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "integrations.default_daily_credit_limit",
            {"type": "integer", "minimum": 0, "maximum": 100000},
            200,
            "Daily credit limit proposed on the MCP consent screen and applied to API keys without their own limit",
            True,
        ),
        SettingDefinition(
            "integrations.max_daily_credit_limit",
            {"type": "integer", "minimum": 0, "maximum": 1000000},
            5000,
            "Highest daily credit limit a user may set for one MCP client or API key",
            True,
        ),
        SettingDefinition(
            "integrations.max_api_keys_per_user",
            {"type": "integer", "minimum": 1, "maximum": 50},
            10,
            "API keys one user may keep that are neither revoked nor expired",
            True,
        ),
        SettingDefinition(
            "integrations.max_clients_per_user",
            {"type": "integer", "minimum": 1, "maximum": 100},
            20,
            "MCP clients one user may have connected at the same time",
            True,
        ),
        SettingDefinition(
            "onboarding.welcome_credits",
            {"type": "integer", "minimum": 0, "maximum": 10000},
            0,
            "Promotional credits granted once when a new account is verified; zero grants none",
            True,
        ),
        SettingDefinition(
            "limits.user_daily_jobs",
            {"type": "integer", "minimum": 0, "maximum": 10000},
            50,
            "Videos one user may start per UTC day; zero removes the cap",
            False,
        ),
        SettingDefinition(
            "limits.user_daily_credits",
            {"type": "integer", "minimum": 0, "maximum": 10000000},
            2000,
            "Credits one user may spend per UTC day; zero removes the cap",
            False,
        ),
        SettingDefinition(
            "limits.llm_daily_spend_micros_usd",
            {"type": "integer", "minimum": 0, "maximum": 1000000000000},
            0,
            "Model spend in millionths of a US dollar per UTC day after which new jobs and MCP submissions pause; "
            "zero removes the cap",
            False,
        ),
        SettingDefinition(
            "abuse.velocity_jobs_per_hour",
            {"type": "integer", "minimum": 1, "maximum": 10000},
            30,
            "Jobs one user may create in an hour before the account is flagged for review",
            False,
        ),
        SettingDefinition(
            "abuse.auto_limit_enabled",
            {"type": "boolean"},
            True,
            "Whether a flagged account is limited automatically until an admin reviews it",
            False,
        ),
        SettingDefinition(
            "abuse.auto_limit_hours",
            {"type": "integer", "minimum": 1, "maximum": 720},
            24,
            "Hours an automatic limit lasts unless an admin lifts it earlier",
            False,
        ),
        SettingDefinition(
            "support.email",
            {"type": "string", "maxLength": 254, "pattern": EMAIL_OR_EMPTY_PATTERN},
            "",
            "Address that receives contact form messages and is published as the grievance contact; empty disables it",
            True,
        ),
        SettingDefinition(
            "legal.terms_version",
            {"type": "string", "minLength": 1, "maxLength": 40, "pattern": VERSION_LABEL_PATTERN},
            LEGAL_DOCUMENTS_VERSION,
            "Version label of the terms of service; change it whenever the terms change",
            True,
        ),
        SettingDefinition(
            "legal.privacy_version",
            {"type": "string", "minLength": 1, "maxLength": 40, "pattern": VERSION_LABEL_PATTERN},
            LEGAL_DOCUMENTS_VERSION,
            "Version label of the privacy policy; change it whenever the policy changes",
            True,
        ),
    )


MFA_REQUIRED_FOR_ADMINS_SETTING = "auth.mfa_required_for_admins"


def auth_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            MFA_REQUIRED_FOR_ADMINS_SETTING,
            {"type": "boolean"},
            True,
            "Whether a session must have passed multi-factor authentication to use any permission "
            "the default user role does not hold",
            False,
        ),
    )


INJECTION_MODEL_PATTERN = "^(" + "|".join(re.escape(model) for model in INJECTION_MODEL_IDS) + ")$"


def safety_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "safety.thresholds",
            {"type": "string", "minLength": 2, "maxLength": 20000},
            thresholds_json(DEFAULT_MODERATION_THRESHOLDS),
            "JSON moderation thresholds in thousandths per category, with overrides per subject type: "
            "a score at or above review holds the subject for review and at or above block refuses it",
            False,
            check=check_moderation_thresholds,
        ),
        SettingDefinition(
            "safety.fail_closed",
            {"type": "string", "minLength": 2, "maxLength": 1000},
            fail_closed_json(DEFAULT_FAIL_CLOSED),
            "JSON switches per check (moderation, injection, child_safety, malware, likeness) that block the "
            "guarded action when the check is unavailable; child safety and malware cannot be relaxed in production",
            False,
            check=check_fail_closed,
        ),
        SettingDefinition(
            "safety.injection_model",
            {"type": "string", "minLength": 1, "maxLength": 40, "pattern": INJECTION_MODEL_PATTERN},
            DEFAULT_INJECTION_MODEL,
            "Local prompt-injection classifier: the multilingual 86M model or the 22M model with the model guard "
            "deciding non-English text",
            False,
        ),
        SettingDefinition(
            "safety.injection_threshold_milli",
            {"type": "integer", "minimum": 500, "maximum": 1000},
            900,
            "Prompt-injection classifier score in thousandths at or above which a window is malicious",
            False,
        ),
        SettingDefinition(
            "safety.review_hold_hours",
            {"type": "integer", "minimum": 1, "maximum": 720},
            48,
            "Hours a job may stay held for a safety review before it is cancelled and its credits released",
            False,
        ),
    )


def brand_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "brand.max_profiles_per_user",
            {"type": "integer", "minimum": 1, "maximum": 50},
            10,
            "Brand profiles one user may keep",
            True,
        ),
        SettingDefinition(
            "brand.max_pronunciations",
            {"type": "integer", "minimum": 0, "maximum": 200},
            200,
            "Pronunciation entries one brand profile may hold",
            True,
        ),
        SettingDefinition(
            "brand.max_banned_words",
            {"type": "integer", "minimum": 0, "maximum": 200},
            200,
            "Banned words one brand profile may hold",
            True,
        ),
        SettingDefinition(
            "brand.logo_max_bytes",
            {"type": "integer", "minimum": 65536, "maximum": 10485760},
            2097152,
            "Maximum size in bytes of an uploaded brand logo",
            True,
        ),
    )


def media_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "media.enabled",
            {"type": "boolean"},
            True,
            "Whether scenes may use images and stock clips at all; off makes every scene code only",
            True,
        ),
        SettingDefinition(
            "media.generation_enabled",
            {"type": "boolean"},
            True,
            "Whether scene images may be generated by an image model",
            True,
        ),
        SettingDefinition(
            "media.stock_enabled",
            {"type": "boolean"},
            True,
            "Whether scenes may use licensed stock photos and clips",
            True,
        ),
        SettingDefinition(
            "media.uploads_enabled",
            {"type": "boolean"},
            True,
            "Whether users may upload their own scene images; always off in production without a child-safety provider",
            True,
        ),
        SettingDefinition(
            "media.scene_upload_max_bytes",
            {"type": "integer", "minimum": 1048576, "maximum": 20971520},
            10485760,
            "Largest scene image in bytes a user may upload",
            True,
        ),
        SettingDefinition(
            "media.max_requests_per_job",
            {"type": "integer", "minimum": 0, "maximum": 24},
            8,
            "Media requests one storyboard may contain across its scenes",
            True,
        ),
        SettingDefinition(
            "media.max_generated_images_per_job",
            {"type": "integer", "minimum": 0, "maximum": 24},
            6,
            "Scene images one job may generate, regenerations included",
            True,
        ),
        SettingDefinition(
            "media.max_clip_seconds",
            {"type": "integer", "minimum": 1, "maximum": 8},
            8,
            "Longest stock clip in seconds a scene may use",
            True,
        ),
        SettingDefinition(
            "charging.generated_image_credits",
            {"type": "integer", "minimum": 0, "maximum": 100000},
            5,
            "Credits charged for each generated scene image; stock media is free",
            True,
        ),
    )


STUDIO_SCANNED_UPLOAD_BYTES = 64 * 1024 * 1024
STUDIO_DEFAULT_UPLOAD_BYTES = 60 * 1024 * 1024


def studio_definitions() -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "studio.enabled",
            {"type": "boolean"},
            True,
            "Whether Motionile Studio accepts new projects, edits, agent turns and exports",
            True,
        ),
        SettingDefinition(
            "studio.agent_enabled",
            {"type": "boolean"},
            True,
            "Whether the Studio chat agent accepts new turns",
            True,
        ),
        SettingDefinition(
            "studio.max_projects_per_user",
            {"type": "integer", "minimum": 1, "maximum": 1000},
            50,
            "Studio projects one user may keep",
            True,
        ),
        SettingDefinition(
            "studio.max_assets_per_project",
            {"type": "integer", "minimum": 1, "maximum": 200},
            50,
            "Media items one Studio project may hold",
            True,
        ),
        SettingDefinition(
            "studio.upload_max_bytes",
            {"type": "integer", "minimum": 1024 * 1024, "maximum": STUDIO_SCANNED_UPLOAD_BYTES},
            STUDIO_DEFAULT_UPLOAD_BYTES,
            "Largest footage upload in bytes; capped by the malware scanner's stream limit of 64 MiB",
            True,
        ),
        SettingDefinition(
            "studio.upload_max_seconds",
            {"type": "integer", "minimum": 10, "maximum": 1800},
            1800,
            "Longest footage upload in seconds",
            True,
        ),
        SettingDefinition(
            "studio.transcript_max_seconds",
            {"type": "integer", "minimum": 0, "maximum": 1800},
            600,
            "Longest audio that is transcribed for captions and the agent; 0 turns transcription off",
            True,
        ),
        SettingDefinition(
            "studio.agent_max_steps",
            {"type": "integer", "minimum": 1, "maximum": 3},
            3,
            "Model calls one agent turn may make, including retries after refused operations",
            False,
        ),
        SettingDefinition(
            "studio.agent_token_budget",
            {"type": "integer", "minimum": 2000, "maximum": 200000},
            40000,
            "Prompt and output tokens one agent turn may use",
            False,
        ),
        SettingDefinition(
            "charging.studio_agent_turn_credits",
            {"type": "integer", "minimum": 0, "maximum": 10000},
            2,
            "Credits charged for each successful Studio agent turn",
            True,
        ),
        SettingDefinition(
            "charging.studio_export_base_credits",
            {"type": "integer", "minimum": 0, "maximum": 100000},
            2,
            "Credits charged for every Studio export before the per-second cost",
            True,
        ),
        SettingDefinition(
            "charging.studio_export_millicredits_per_second_720p",
            {"type": "integer", "minimum": 0, "maximum": 1000000},
            100,
            "Thousandths of a credit per second of a 720p Studio export",
            True,
        ),
        SettingDefinition(
            "charging.studio_export_millicredits_per_second_1080p",
            {"type": "integer", "minimum": 0, "maximum": 1000000},
            200,
            "Thousandths of a credit per second of a 1080p Studio export",
            True,
        ),
        SettingDefinition(
            "studio.max_assets_per_user_per_day",
            {"type": "integer", "minimum": 1, "maximum": 1000},
            100,
            "Uploads and imports one user may start per UTC day, deleted media included",
            True,
        ),
        SettingDefinition(
            "studio.transcript_daily_seconds_per_user",
            {"type": "integer", "minimum": 60, "maximum": 86400},
            3600,
            "Seconds of Studio audio one user may have transcribed per UTC day",
            True,
        ),
        SettingDefinition(
            "studio.transcript_cost_micros_per_minute",
            {"type": "integer", "minimum": 0, "maximum": 10000000},
            6000,
            "Provider cost in micro-USD per minute of Studio transcription, recorded in usage records",
            False,
        ),
    )


RUNTIME_ONE_TWO_DEFAULT_ENVIRONMENTS = frozenset({AppEnv.LOCAL, AppEnv.CI})


def runtime_one_two_default_for(environment: AppEnv) -> bool:
    return environment in RUNTIME_ONE_TWO_DEFAULT_ENVIRONMENTS


def runtime_library_definitions(environment: AppEnv) -> tuple[SettingDefinition, ...]:
    return (
        SettingDefinition(
            "render.runtime_1_2_enabled",
            {"type": "boolean"},
            runtime_one_two_default_for(environment),
            "Whether new scenes are written as scene-module@2 for runtime@1.2 with registry libraries and components",
            False,
        ),
        SettingDefinition(
            "render.max_libraries_per_scene",
            {"type": "integer", "minimum": 0, "maximum": 10},
            3,
            "Most registry libraries besides GSAP one scene may declare; RENDER_MAX_LIBRARIES_PER_SCENE caps it",
            False,
        ),
        SettingDefinition(
            "render.max_job_weight",
            {"type": "integer", "minimum": 1, "maximum": 1000},
            60,
            "Most render-cost weight units one video may use across its scenes",
            False,
        ),
        SettingDefinition(
            "charging.library_weight_percent",
            {"type": "integer", "minimum": 0, "maximum": 100},
            0,
            "Percentage added to a video's charge for each render-cost weight unit above 1, averaged over its scenes",
            True,
        ),
    )


SETTING_DEFINITIONS = (
    SettingDefinition(
        "preferences.styles",
        {
            "type": "array",
            "items": {"type": "string", "pattern": r"^[a-z0-9]+(-[a-z0-9]+)*$"},
            "minItems": 1,
            "maxItems": 50,
            "uniqueItems": True,
        },
        ["minimal-dark", "whiteboard", "blueprint", "terminal", "editorial-light"],
        "Allowed default video style slugs",
        True,
    ),
    SettingDefinition(
        "preferences.paces",
        {
            "type": "array",
            "items": {"type": "string", "enum": ["slow", "normal", "fast"]},
            "minItems": 1,
            "uniqueItems": True,
        },
        ["slow", "normal", "fast"],
        "Allowed narration pace values",
        True,
    ),
    SettingDefinition(
        "preferences.languages",
        {
            "type": "array",
            "items": {"type": "string", "pattern": r"^[a-z]{2,3}(-[A-Z]{2})?$"},
            "minItems": 1,
            "maxItems": 100,
            "uniqueItems": True,
        },
        ["en", "en-IN", "hi-IN"],
        "Allowed narration languages",
        True,
    ),
    SettingDefinition(
        "preferences.depths",
        {
            "type": "array",
            "items": {"type": "string", "enum": ["overview", "standard", "deep"]},
            "minItems": 1,
            "uniqueItems": True,
        },
        ["overview", "standard", "deep"],
        "Allowed explanation depths",
        True,
    ),
    SettingDefinition(
        "preferences.aspects",
        {
            "type": "array",
            "items": {"type": "string", "enum": ["16:9", "9:16", "1:1"]},
            "minItems": 1,
            "uniqueItems": True,
        },
        ["16:9", "9:16", "1:1"],
        "Allowed default video aspect ratios",
        True,
    ),
    SettingDefinition(
        "uploads.avatar_max_bytes",
        {"type": "integer", "minimum": 1024, "maximum": 10485760},
        2097152,
        "Maximum avatar source size in bytes",
        False,
    ),
    SettingDefinition(
        "catalog.explore_page_size",
        {"type": "integer", "minimum": 6, "maximum": 100},
        24,
        "Default public catalog page size",
        True,
    ),
    SettingDefinition(
        "billing.subscription_rollover",
        {"type": "boolean"},
        False,
        "Whether new subscription credits roll over instead of expiring at the end of the billing period",
        False,
    ),
    SettingDefinition(
        "voices.max_cloned_per_user",
        {"type": "integer", "minimum": 0, "maximum": 20},
        3,
        "Maximum number of cloned voices a user can keep",
        False,
    ),
    SettingDefinition(
        "voices.clone_credit_cost",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        0,
        "Credits reserved when a voice clone is submitted",
        False,
    ),
    SettingDefinition(
        "voices.consent_statement",
        {"type": "string", "minLength": 50, "maxLength": 4000},
        VOICE_CONSENT_STATEMENT,
        "Consent statement a user accepts before cloning a voice",
        True,
    ),
    SettingDefinition(
        "voices.consent_statement_version",
        {"type": "string", "minLength": 1, "maxLength": 40, "pattern": r"^[A-Za-z0-9][A-Za-z0-9._-]*$"},
        "2026-10-19",
        "Version label of the voice consent statement; change it whenever the statement changes",
        True,
    ),
    SettingDefinition(
        "ai.model_routing",
        {"type": "string", "minLength": 2, "maxLength": 20000},
        DEFAULT_ROUTING_JSON,
        "JSON routing per AI task: primary model, ordered fallbacks, temperature, output tokens and timeout",
        False,
        check=check_model_routing,
    ),
    SettingDefinition(
        "ai.job_token_budget",
        {"type": "integer", "minimum": 10000, "maximum": 5000000},
        600000,
        "Model tokens one job may use before it stops with budget_exceeded",
        False,
    ),
    SettingDefinition(
        "ai.max_repairs",
        {"type": "integer", "minimum": 0, "maximum": 3},
        2,
        "Repair attempts per scene before the safe fallback scene replaces it",
        False,
    ),
    SettingDefinition(
        "ai.scene_concurrency",
        {"type": "integer", "minimum": 1, "maximum": 8},
        4,
        "Scene modules generated in parallel per job",
        False,
    ),
    SettingDefinition(
        "ai.approval_timeout_hours",
        {"type": "integer", "minimum": 1, "maximum": 720},
        168,
        "Hours a job may wait for storyboard approval before it is cancelled and its credits released",
        False,
    ),
    SettingDefinition(
        "ai.stage_timeout_minutes",
        {"type": "integer", "minimum": 5, "maximum": 240},
        30,
        "Minutes a job may stay in one stage before the sweeper fails it and releases its credits",
        False,
    ),
    SettingDefinition(
        "ai.speaking_rate_min_milli_wps",
        {"type": "integer", "minimum": 1000, "maximum": 4000},
        2000,
        "Slowest narration rate a storyboard scene may plan, in thousandths of a word per second",
        False,
    ),
    SettingDefinition(
        "ai.speaking_rate_max_milli_wps",
        {"type": "integer", "minimum": 1000, "maximum": 5000},
        2800,
        "Fastest narration rate a storyboard scene may plan, in thousandths of a word per second",
        False,
    ),
    SettingDefinition(
        "ai.skill_token_budget",
        {"type": "integer", "minimum": 1000, "maximum": 60000},
        12000,
        "Token budget for the full content of the skills selected for one generation",
        False,
    ),
    SettingDefinition(
        "ai.visual_review_enabled",
        {"type": "boolean"},
        True,
        "Whether sampled key frames are reviewed by a vision model before rendering",
        False,
    ),
    SettingDefinition(
        "charging.base_credits",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        20,
        "Credits charged for every video before the per-second cost",
        True,
    ),
    SettingDefinition(
        "charging.credits_per_second",
        {"type": "integer", "minimum": 0, "maximum": 10000},
        2,
        "Credits charged per second of final video duration",
        True,
    ),
    SettingDefinition(
        "charging.extra_aspect_percent",
        {"type": "integer", "minimum": 0, "maximum": 300},
        40,
        "Percentage added to the subtotal for each aspect after the first",
        True,
    ),
    SettingDefinition(
        "charging.cloned_voice_premium",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        10,
        "Credits added when the narration uses a cloned voice",
        True,
    ),
    SettingDefinition(
        "charging.web_search_credits",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        5,
        "Credits added when web search runs for a video",
        True,
    ),
    SettingDefinition(
        "charging.custom_base_credits",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        10,
        "Credits charged for every custom render before the per-second cost",
        True,
    ),
    SettingDefinition(
        "charging.custom_credits_per_second",
        {"type": "integer", "minimum": 0, "maximum": 10000},
        1,
        "Credits charged per second of a custom render's final duration",
        True,
    ),
    SettingDefinition(
        "charging.custom_repair_percent",
        {"type": "integer", "minimum": 0, "maximum": 100},
        50,
        "Percentage added to a custom render when automatic repair is requested",
        True,
    ),
    SettingDefinition(
        "memory.max_per_user",
        {"type": "integer", "minimum": 10, "maximum": 5000},
        500,
        "Active and proposed memories one user may keep",
        True,
    ),
    SettingDefinition(
        "memory.max_length",
        {"type": "integer", "minimum": 50, "maximum": 500},
        500,
        "Maximum characters of one memory",
        True,
    ),
    SettingDefinition(
        "memory.recall_token_budget",
        {"type": "integer", "minimum": 100, "maximum": 4000},
        600,
        "Prompt tokens the recalled memories of one generation may use",
        False,
    ),
    SettingDefinition(
        "memory.recall_limit",
        {"type": "integer", "minimum": 1, "maximum": 20},
        8,
        "Memories recalled for one generation",
        False,
    ),
    SettingDefinition(
        "memory.dedup_similarity_milli",
        {"type": "integer", "minimum": 700, "maximum": 1000},
        920,
        "Similarity in thousandths above which a candidate merges with a memory or matches a rejected one",
        False,
    ),
    SettingDefinition(
        "memory.proposals_per_job",
        {"type": "integer", "minimum": 0, "maximum": 10},
        3,
        "Memory proposals extracted from one finished job",
        False,
    ),
    SettingDefinition(
        "knowledge.max_sources_per_user",
        {"type": "integer", "minimum": 1, "maximum": 500},
        50,
        "Knowledge sources one user may keep",
        True,
    ),
    SettingDefinition(
        "knowledge.max_chunks_per_user",
        {"type": "integer", "minimum": 100, "maximum": 200000},
        20000,
        "Indexed chunks across all knowledge sources of one user",
        False,
    ),
    SettingDefinition(
        "knowledge.max_upload_bytes",
        {"type": "integer", "minimum": 1048576, "maximum": 104857600},
        20971520,
        "Maximum size in bytes of an uploaded knowledge document",
        True,
    ),
    SettingDefinition(
        "knowledge.max_pages",
        {"type": "integer", "minimum": 1, "maximum": 2000},
        200,
        "Maximum pages read from one uploaded document",
        False,
    ),
    SettingDefinition(
        "knowledge.max_characters",
        {"type": "integer", "minimum": 10000, "maximum": 5000000},
        400000,
        "Maximum extracted characters kept from one knowledge source",
        False,
    ),
    SettingDefinition(
        "knowledge.url_timeout_seconds",
        {"type": "integer", "minimum": 3, "maximum": 60},
        15,
        "Seconds allowed to fetch one web page for a knowledge source",
        False,
    ),
    SettingDefinition(
        "knowledge.url_max_bytes",
        {"type": "integer", "minimum": 102400, "maximum": 52428800},
        5242880,
        "Maximum bytes read from one fetched web page",
        False,
    ),
    SettingDefinition(
        "knowledge.domain_rate_limit_per_minute",
        {"type": "integer", "minimum": 1, "maximum": 120},
        6,
        "Page fetches per minute allowed against one domain across all users",
        False,
    ),
    SettingDefinition(
        "rag.token_budget",
        {"type": "integer", "minimum": 500, "maximum": 20000},
        3000,
        "Prompt tokens the retrieved passages of one generation may use",
        False,
    ),
    SettingDefinition(
        "rag.top_k",
        {"type": "integer", "minimum": 1, "maximum": 30},
        8,
        "Passages retrieved for one generation before the token budget applies",
        False,
    ),
    SettingDefinition(
        "rag.rerank_enabled",
        {"type": "boolean"},
        False,
        "Whether retrieved passages are reranked by a model before they reach the prompt",
        False,
    ),
    SettingDefinition(
        "search.web_retention_days",
        {"type": "integer", "minimum": 1, "maximum": 365},
        30,
        "Days a web search source and its chunks are kept before the purge deletes them",
        False,
    ),
    SettingDefinition(
        "search.max_results",
        {"type": "integer", "minimum": 1, "maximum": 10},
        5,
        "Web pages fetched and ingested for one search",
        False,
    ),
    SettingDefinition(
        "search.domain_blocklist",
        {"type": "array", "items": {"type": "string", "pattern": DOMAIN_PATTERN}, "maxItems": 500, "uniqueItems": True},
        [],
        "Domains and their subdomains that web search results and fetches must never use",
        False,
    ),
    SettingDefinition(
        "search.domain_allowlist",
        {"type": "array", "items": {"type": "string", "pattern": DOMAIN_PATTERN}, "maxItems": 500, "uniqueItems": True},
        [],
        "When not empty, the only domains and their subdomains web search results and fetches may use",
        False,
    ),
    SettingDefinition(
        "skills.max_per_user",
        {"type": "integer", "minimum": 1, "maximum": 200},
        30,
        "Custom skills one user may keep",
        True,
    ),
    SettingDefinition(
        "skills.max_versions_per_skill",
        {"type": "integer", "minimum": 2, "maximum": 500},
        50,
        "Versions one custom skill keeps; saving another prunes the oldest ones that are not in use",
        False,
    ),
    SettingDefinition(
        "skills.max_bytes_per_user",
        {"type": "integer", "minimum": 5242880, "maximum": 1073741824},
        52428800,
        "Bytes of skill text and files one user may store across all versions of all skills",
        False,
    ),
    SettingDefinition(
        "skills.preview_credits",
        {"type": "integer", "minimum": 0, "maximum": 100000},
        15,
        "Credits charged for a ten second preview video of one custom skill",
        True,
    ),
    SettingDefinition(
        "jobs.max_active_per_user",
        {"type": "integer", "minimum": 1, "maximum": 10},
        2,
        "Jobs a user may have queued or running at the same time",
        False,
    ),
    SettingDefinition(
        "evals.ci_live_budget_micros_usd",
        {"type": "integer", "minimum": 0, "maximum": 100000000},
        2000000,
        "Spending cap in millionths of a US dollar for the live eval subset that runs on pull requests",
        False,
    ),
    *publishing_credit_definitions(),
    SettingDefinition(
        "publishing.max_attempts",
        {"type": "integer", "minimum": 1, "maximum": 10},
        4,
        "Attempts one publication target makes before it fails on transient errors",
        False,
    ),
    SettingDefinition(
        "publishing.retry_backoff_seconds",
        {"type": "integer", "minimum": 5, "maximum": 3600},
        30,
        "Base delay in seconds of the exponential backoff between transient publishing retries",
        False,
    ),
    SettingDefinition(
        "publishing.reconcile_delay_seconds",
        {"type": "integer", "minimum": 30, "maximum": 86400},
        300,
        "Seconds between the immediate status check of an unknown target and its second and last automatic check",
        False,
    ),
    SettingDefinition(
        "publishing.scheduler_enabled",
        {"type": "boolean"},
        True,
        "Whether the dispatcher starts due scheduled publications",
        False,
    ),
    SettingDefinition(
        "publishing.max_schedule_days",
        {"type": "integer", "minimum": 1, "maximum": 90},
        30,
        "How far ahead a publication may be scheduled",
        True,
    ),
    SettingDefinition(
        "publishing.token_refresh_lead_minutes",
        {"type": "integer", "minimum": 5, "maximum": 1440},
        60,
        "Minutes before expiry at which the periodic task refreshes an account token",
        False,
    ),
    *launch_definitions(),
    *auth_definitions(),
    *safety_definitions(),
    *brand_definitions(),
    *media_definitions(),
    *studio_definitions(),
    *runtime_library_definitions(get_settings().app.env),
)

SETTINGS = {item.key: item for item in SETTING_DEFINITIONS}


def validate_setting(key: str, value: object) -> SettingValue:  # noqa: PLR0912
    definition = SETTINGS[key]
    schema = definition.schema
    expected = schema["type"]
    if expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Setting must be an integer")
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if (isinstance(minimum, int) and value < minimum) or (isinstance(maximum, int) and value > maximum):
            raise ValueError("Setting is outside its allowed range")
        return value
    if expected == "array":
        values = cast("list[object]", value) if isinstance(value, list) else None
        if values is None or not all(isinstance(item, str) for item in values):
            raise ValueError("Setting must be an array of strings")
        strings = cast("list[str]", values)
        minimum_items = schema.get("minItems")
        maximum_items = schema.get("maxItems")
        if isinstance(minimum_items, int) and len(strings) < minimum_items:
            raise ValueError("Setting has too few items")
        if isinstance(maximum_items, int) and len(strings) > maximum_items:
            raise ValueError("Setting has too many items")
        if schema.get("uniqueItems") and len(strings) != len(set(strings)):
            raise ValueError("Setting items must be unique")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            typed_item_schema = cast("dict[str, object]", item_schema)
            enum = typed_item_schema.get("enum")
            enum_values = cast("list[object]", enum) if isinstance(enum, list) else None
            if (
                enum_values is not None
                and all(isinstance(item, str) for item in enum_values)
                and any(item not in cast("list[str]", enum_values) for item in strings)
            ):
                raise ValueError("Setting contains an unsupported item")
            pattern = typed_item_schema.get("pattern")
            if isinstance(pattern, str) and any(re.fullmatch(pattern, item) is None for item in strings):
                raise ValueError("Setting contains an invalid item")
        return strings
    if expected == "boolean" and isinstance(value, bool):
        return value
    if expected == "string" and isinstance(value, str):
        minimum_length = schema.get("minLength")
        maximum_length = schema.get("maxLength")
        if isinstance(minimum_length, int) and len(value) < minimum_length:
            raise ValueError("Setting is too short")
        if isinstance(maximum_length, int) and len(value) > maximum_length:
            raise ValueError("Setting is too long")
        string_pattern = schema.get("pattern")
        if isinstance(string_pattern, str) and re.fullmatch(string_pattern, value) is None:
            raise ValueError("Setting has an invalid format")
        if definition.check is not None:
            definition.check(value)
        return value
    raise ValueError("Setting value has the wrong type")
