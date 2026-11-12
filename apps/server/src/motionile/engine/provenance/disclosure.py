from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from motionile.engine.provenance.types import AiDisclosure, DisclosureInputs, DisclosureMethod, PlatformDisclosure

CAPTION_LINES: Final[Mapping[AiDisclosure, str]] = {
    AiDisclosure.AI_ASSISTED: "Made with AI.",
    AiDisclosure.REALISTIC_SYNTHETIC: "Made with AI: this video contains realistic AI-generated media.",
}
ARTICLE_LINES: Final[Mapping[AiDisclosure, str]] = {
    AiDisclosure.AI_ASSISTED: "This article was created with the help of AI.",
    AiDisclosure.REALISTIC_SYNTHETIC: (
        "This article was created with the help of AI, and its video contains realistic AI-generated media."
    ),
}


@dataclass(frozen=True, slots=True)
class PlatformRule:
    field: str | None
    method: DisclosureMethod
    assisted_default: bool
    assisted_required: bool = False


PLATFORM_RULES: Final[Mapping[str, PlatformRule]] = {
    "youtube": PlatformRule("status.containsSyntheticMedia", DisclosureMethod.PLATFORM_FIELD, assisted_default=False),
    "instagram": PlatformRule("is_ai_generated", DisclosureMethod.PLATFORM_FIELD, assisted_default=True),
    "facebook": PlatformRule("is_ai_generated", DisclosureMethod.PLATFORM_FIELD, assisted_default=True),
    "threads": PlatformRule("is_made_with_ai", DisclosureMethod.PLATFORM_FIELD, assisted_default=True),
    "tiktok": PlatformRule("post_info.is_aigc", DisclosureMethod.PLATFORM_FIELD, assisted_default=True),
    "x": PlatformRule("made_with_ai", DisclosureMethod.PLATFORM_FIELD, assisted_default=True),
    "linkedin": PlatformRule(None, DisclosureMethod.CAPTION_LINE, assisted_default=False),
    "devto": PlatformRule(None, DisclosureMethod.ARTICLE_LINE, assisted_default=True, assisted_required=True),
    "hashnode": PlatformRule(None, DisclosureMethod.ARTICLE_LINE, assisted_default=True),
    "blogger": PlatformRule(None, DisclosureMethod.ARTICLE_LINE, assisted_default=True),
    "wordpress": PlatformRule(None, DisclosureMethod.ARTICLE_LINE, assisted_default=True),
    "ghost": PlatformRule(None, DisclosureMethod.ARTICLE_LINE, assisted_default=True),
}
INBOX_PLATFORMS: Final = frozenset({"tiktok"})
CONTENT_CREDENTIAL_LABELING_PLATFORMS: Final = frozenset(
    {"youtube", "instagram", "facebook", "threads", "tiktok", "linkedin"}
)


class UnknownDisclosurePlatformError(ValueError):
    def __init__(self, platform: str) -> None:
        super().__init__(f"no disclosure rule for platform {platform}")
        self.platform = platform


def compute_disclosure(inputs: DisclosureInputs) -> AiDisclosure:
    if inputs.photographic_generated_images > 0 or inputs.generated_clips > 0 or inputs.cloned_voice:
        return AiDisclosure.REALISTIC_SYNTHETIC
    return AiDisclosure.AI_ASSISTED


def platform_rule(platform: str) -> PlatformRule:
    rule = PLATFORM_RULES.get(platform)
    if rule is None:
        raise UnknownDisclosurePlatformError(platform)
    return rule


def platform_disclosure(disclosure: AiDisclosure, platform: str, *, inbox_upload: bool = False) -> PlatformDisclosure:
    rule = platform_rule(platform)
    if inbox_upload and platform not in INBOX_PLATFORMS:
        raise UnknownDisclosurePlatformError(platform)
    realistic = disclosure is AiDisclosure.REALISTIC_SYNTHETIC
    required = realistic or rule.assisted_required
    value = required or rule.assisted_default
    if inbox_upload:
        return PlatformDisclosure(
            platform=platform,
            field=None,
            value=value,
            required=required,
            locked=required,
            method=DisclosureMethod.CREATOR_IN_APP,
        )
    return PlatformDisclosure(
        platform=platform, field=rule.field, value=value, required=required, locked=required, method=rule.method
    )


def caption_line(disclosure: AiDisclosure) -> str:
    return CAPTION_LINES[disclosure]


def article_line(disclosure: AiDisclosure) -> str:
    return ARTICLE_LINES[disclosure]


def disclosure_line(disclosure: AiDisclosure, method: DisclosureMethod) -> str | None:
    if method is DisclosureMethod.CAPTION_LINE:
        return caption_line(disclosure)
    if method is DisclosureMethod.ARTICLE_LINE:
        return article_line(disclosure)
    return None


def labels_from_content_credentials(platform: str) -> bool:
    return platform in CONTENT_CREDENTIAL_LABELING_PLATFORMS
