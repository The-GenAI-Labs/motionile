from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from pydantic import JsonValue

from motionile.core.errors import FieldError
from motionile.engine.provenance import AiDisclosure, DisclosureMethod, PlatformDisclosure
from motionile.engine.provenance.disclosure import disclosure_line, platform_disclosure, platform_rule
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import DisclosureRequiredError
from motionile.modules.publishing.models import PublicationTarget
from motionile.modules.publishing.providers.article_content import DISCLOSURE_LINE_SETTING
from motionile.modules.publishing.publication_schemas import TargetDisclosureView

DISCLOSURE_SETTING: Final = "aiDisclosure"
NATIVE_SETTINGS: Final[Mapping[Platform, str]] = {
    Platform.YOUTUBE: "contains_synthetic_media",
    Platform.INSTAGRAM: "is_ai_generated",
    Platform.FACEBOOK: "is_ai_generated",
    Platform.THREADS: "is_made_with_ai",
    Platform.TIKTOK: "is_aigc",
    Platform.X: "made_with_ai",
}
REQUIRED_MESSAGE: Final = "This video must be labelled as made with AI on this platform; the label cannot be removed."


@dataclass(frozen=True, slots=True)
class TargetDisclosure:
    rule: PlatformDisclosure
    applied: bool

    @property
    def method(self) -> DisclosureMethod | None:
        return self.rule.method if self.applied else None


def requested_choice(platform: Platform, settings: Mapping[str, JsonValue]) -> bool | None:
    choice = settings.get(DISCLOSURE_SETTING)
    if isinstance(choice, bool):
        return choice
    native = NATIVE_SETTINGS.get(platform)
    value = settings.get(native) if native is not None else None
    return value if isinstance(value, bool) else None


def resolve_disclosure(
    disclosure: AiDisclosure, platform: Platform, settings: Mapping[str, JsonValue], *, field: str
) -> TargetDisclosure:
    rule = platform_disclosure(disclosure, platform.value)
    choice = requested_choice(platform, settings)
    if rule.required and choice is False:
        raise DisclosureRequiredError(
            REQUIRED_MESSAGE, errors=[FieldError(field=field, message=REQUIRED_MESSAGE, type="disclosure_required")]
        )
    return TargetDisclosure(rule, rule.required or (choice if choice is not None else rule.value))


def disclosed_settings(
    platform: Platform, settings: Mapping[str, JsonValue], disclosure: AiDisclosure, resolved: TargetDisclosure
) -> dict[str, JsonValue]:
    updated = {key: value for key, value in settings.items() if key != DISCLOSURE_LINE_SETTING}
    updated[DISCLOSURE_SETTING] = resolved.applied
    native = NATIVE_SETTINGS.get(platform)
    if native is not None:
        updated[native] = resolved.applied
    line = disclosure_line(disclosure, resolved.rule.method) if resolved.applied else None
    if line is not None:
        updated[DISCLOSURE_LINE_SETTING] = line
    return updated


def apply_disclosure(target: PublicationTarget, disclosure: AiDisclosure, *, field: str) -> TargetDisclosure:
    platform = Platform(target.platform)
    resolved = resolve_disclosure(disclosure, platform, target.settings, field=field)
    target.settings = disclosed_settings(platform, target.settings, disclosure, resolved)
    target.ai_disclosure_required = resolved.rule.required
    target.ai_disclosure_applied = resolved.applied
    method = resolved.method
    target.ai_disclosure_method = method.value if method is not None else None
    return resolved


def disclosure_view(target: PublicationTarget) -> TargetDisclosureView:
    rule = platform_rule(target.platform)
    method = target.ai_disclosure_method
    return TargetDisclosureView(
        required=target.ai_disclosure_required,
        applied=target.ai_disclosure_applied,
        method=DisclosureMethod(method) if method is not None else None,
        field=rule.field,
        locked=target.ai_disclosure_required,
    )
