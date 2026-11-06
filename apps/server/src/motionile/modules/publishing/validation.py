from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from motionile.engine.provenance import DisclosureMethod
from motionile.engine.provenance.disclosure import labels_from_content_credentials
from motionile.modules.publishing.counting import count_text
from motionile.modules.publishing.domain import AccountStatus, ContentKind, CountingMethod, Platform
from motionile.modules.publishing.exceptions import UnknownVariantError
from motionile.modules.publishing.models import ConnectedAccount, PlatformSpec, PublicationTarget
from motionile.modules.publishing.providers import ProviderLimits
from motionile.modules.publishing.providers.article_content import caption_with_disclosure
from motionile.modules.publishing.scopes import DEFAULT_VARIANT, scopes_for

PRIVACY_SETTINGS = ("privacy_level", "privacy_status")
DECLARED_PRIVACY_KEYS = ("creatorPrivacyOptions", "declaredPrivacyOptions")
SCHEDULE_LEAD = timedelta(seconds=30)

type Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    message: str
    field: str | None = None
    severity: Severity = "error"


@dataclass(frozen=True, slots=True)
class MediaFacts:
    duration_ms: int | None
    size_bytes: int | None


@dataclass(frozen=True, slots=True)
class LiveLimits:
    limits: ProviderLimits | None = None
    unavailable: bool = False


@dataclass(frozen=True, slots=True)
class TargetCheck:
    target_id: UUID
    platform: Platform
    issues: list[Issue] = field(default_factory=list[Issue])

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def valid(self) -> bool:
        return not self.errors


def composed_caption(target: PublicationTarget, spec: PlatformSpec) -> str:
    if ContentKind(spec.content_kind) is ContentKind.ARTICLE:
        return target.caption or ""
    caption = caption_with_disclosure(target.caption, target.settings) or ""
    if not target.hashtags:
        return caption
    tags = " ".join(f"#{tag}" for tag in target.hashtags)
    return f"{caption}\n\n{tags}" if caption else tags


def check_account(target: PublicationTarget, account: ConnectedAccount | None, available: bool) -> list[Issue]:
    issues: list[Issue] = []
    if not available:
        issues.append(Issue("platform_not_enabled", "Publishing to this platform is not available yet."))
    if account is None or account.status == AccountStatus.DISCONNECTED.value:
        issues.append(Issue("account_missing", "The connected account no longer exists.", "accountId"))
        return issues
    if account.status != AccountStatus.ACTIVE.value:
        issues.append(Issue("account_needs_reconnect", "Reconnect this account before publishing.", "accountId"))
        return issues
    variant = str(account.metadata_.get("variant", DEFAULT_VARIANT))
    required: set[str] = set()
    try:
        required = set(scopes_for(Platform(target.platform), variant))
    except UnknownVariantError:
        required = set()
    if account.scopes and not required <= set(account.scopes):
        issues.append(
            Issue("scopes_missing", "Reconnect this account to grant the permissions publishing needs.", "accountId")
        )
    return issues


def check_media(target: PublicationTarget, spec: PlatformSpec, media: MediaFacts, live: LiveLimits) -> list[Issue]:
    issues: list[Issue] = []
    if target.aspect not in spec.aspects:
        issues.append(Issue("aspect_unsupported", f"This platform accepts {', '.join(spec.aspects)} videos.", "aspect"))
    if ContentKind(spec.content_kind) is not ContentKind.VIDEO:
        return issues
    limits = live.limits or ProviderLimits()
    if media.duration_ms is not None:
        longest = min(spec.max_duration_ms, limits.max_duration_ms or spec.max_duration_ms)
        if media.duration_ms > longest:
            issues.append(Issue("duration_too_long", "The video is longer than this platform allows.", "aspect"))
        if media.duration_ms < spec.min_duration_ms:
            issues.append(Issue("duration_too_short", "The video is shorter than this platform allows.", "aspect"))
    if media.size_bytes is not None:
        largest = min(spec.max_size_bytes, limits.max_size_bytes or spec.max_size_bytes)
        if media.size_bytes > largest:
            issues.append(Issue("file_too_large", "The video file is larger than this platform allows.", "aspect"))
    if limits.remaining_posts == 0:
        issues.append(Issue("quota_exhausted", "This account reached its publishing quota for now.", "accountId"))
    if live.unavailable:
        issues.append(
            Issue(
                "live_limits_unavailable",
                "The platform limits could not be read; they are checked again when publishing.",
                severity="warning",
            )
        )
    return issues


def check_text(target: PublicationTarget, spec: PlatformSpec) -> list[Issue]:
    issues: list[Issue] = []
    method = CountingMethod(spec.counting_method)
    caption = composed_caption(target, spec)
    if count_text(method, caption) > spec.caption_max_chars:
        issues.append(
            Issue("caption_too_long", f"The caption may hold {spec.caption_max_chars} characters.", "caption")
        )
    if spec.title_max_chars is not None:
        title = target.title or ""
        if not title.strip():
            issues.append(Issue("title_required", "This platform needs a title.", "title"))
        elif count_text(method, title) > spec.title_max_chars:
            issues.append(Issue("title_too_long", f"The title may hold {spec.title_max_chars} characters.", "title"))
    if spec.hashtag_max is not None and len(target.hashtags) > spec.hashtag_max:
        issues.append(Issue("too_many_hashtags", f"This platform accepts {spec.hashtag_max} hashtags.", "hashtags"))
    if (
        ContentKind(spec.content_kind) is ContentKind.ARTICLE
        and not target.article
        and not (target.caption or "").strip()
    ):
        issues.append(Issue("article_required", "Write or generate the article for this platform.", "article"))
    return issues


def check_settings(target: PublicationTarget, spec: PlatformSpec, live: LiveLimits) -> list[Issue]:
    issues: list[Issue] = []
    for name in spec.required_settings:
        value = target.settings.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            issues.append(Issue("setting_required", f"{name} is required for this platform.", f"settings.{name}"))
    if live.limits is not None:
        issues.extend(check_privacy(target, live.limits))
    return issues


def check_disclosure(target: PublicationTarget) -> list[Issue]:
    method = target.ai_disclosure_method
    if method == DisclosureMethod.CREATOR_IN_APP.value:
        return [
            Issue(
                "disclosure_in_app",
                "Label the post as AI-generated in the platform's app before you post it.",
                "settings.aiDisclosure",
                severity="warning",
            )
        ]
    if not target.ai_disclosure_applied and labels_from_content_credentials(target.platform):
        return [
            Issue(
                "disclosure_auto_label",
                "The platform may still label this post as AI-generated from the video's content credentials.",
                "settings.aiDisclosure",
                severity="warning",
            )
        ]
    return []


def declared_privacy(limits: ProviderLimits) -> tuple[str, ...]:
    for key in DECLARED_PRIVACY_KEYS:
        value = limits.details.get(key)
        if isinstance(value, list):
            return tuple(item for item in value if isinstance(item, str))
    return limits.privacy_options


def check_privacy(target: PublicationTarget, limits: ProviderLimits) -> list[Issue]:
    effective = limits.privacy_options
    declared = declared_privacy(limits)
    if not effective and not declared:
        return []
    issues: list[Issue] = []
    for name in PRIVACY_SETTINGS:
        chosen = target.settings.get(name)
        if chosen is None:
            continue
        if chosen not in declared:
            issues.append(
                Issue(
                    "privacy_not_allowed",
                    "This privacy option is not available for the account.",
                    f"settings.{name}",
                )
            )
        elif effective and chosen not in effective:
            issues.append(
                Issue(
                    "privacy_limited_until_audit",
                    "Until the platform finishes reviewing Motionile, this post is published privately.",
                    f"settings.{name}",
                    severity="warning",
                )
            )
    return issues


def check_target(  # noqa: PLR0913
    target: PublicationTarget,
    spec: PlatformSpec,
    account: ConnectedAccount | None,
    *,
    available: bool,
    media: MediaFacts,
    live: LiveLimits,
) -> TargetCheck:
    issues = [
        *check_account(target, account, available),
        *check_media(target, spec, media, live),
        *check_text(target, spec),
        *check_settings(target, spec, live),
        *check_disclosure(target),
    ]
    return TargetCheck(target.id, Platform(target.platform), issues)


def check_schedule(scheduled_at: datetime | None, now: datetime, horizon: timedelta) -> list[Issue]:
    if scheduled_at is None:
        return []
    if scheduled_at <= now:
        return [Issue("schedule_in_past", "Pick a time in the future.", "scheduledAt")]
    if scheduled_at > now + horizon:
        return [Issue("schedule_too_far", f"Schedule at most {horizon.days} days ahead.", "scheduledAt")]
    return []


def distinct_accounts(targets: Sequence[PublicationTarget]) -> bool:
    return len({target.connected_account_id for target in targets}) == len(targets)
