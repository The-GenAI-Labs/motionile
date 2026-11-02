from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class PlatformProfile:
    guidance: str
    inline_hashtags: bool = True
    chapters: bool = False
    forbidden_characters: str = ""


YOUTUBE: Final = PlatformProfile(
    guidance=(
        "A search-friendly video title under the title limit, and a description that opens with a one or two "
        "sentence hook, then a short summary of what the viewer learns. Chapters are added by the pipeline. "
        "No clickbait. Hashtags go last, at most three are shown above the title."
    ),
    chapters=True,
    forbidden_characters="<>",
)
LINKEDIN: Final = PlatformProfile(
    guidance=(
        "Professional and plain. A first line that states the insight, two or three short paragraphs, no slang, "
        "at most two emoji, and a closing question or takeaway. Three to five hashtags at the end."
    )
)
INSTAGRAM: Final = PlatformProfile(
    guidance=(
        "Friendly and visual. A hook in the first line because the rest folds, short lines, a few emoji, "
        "a call to action to save or share, and hashtags after the text."
    )
)
FACEBOOK: Final = PlatformProfile(
    guidance=(
        "Conversational and warm. Two or three short sentences that invite the reader to watch, an optional "
        "question, and at most three hashtags."
    )
)
THREADS: Final = PlatformProfile(
    guidance=(
        "Casual and short, like a thought shared with friends. One to three sentences, no more than one hashtag, "
        "at most one emoji."
    )
)
X: Final = PlatformProfile(
    guidance=(
        "Punchy and compact: one strong claim or question and a reason to watch. Stay well inside the limit, "
        "which counts emoji and most non-Latin characters double. At most two hashtags."
    )
)
TIKTOK: Final = PlatformProfile(
    guidance=(
        "Energetic and curious. A one line hook that works without sound, a short promise of what the viewer "
        "learns, and three to five trending style hashtags."
    )
)
ARTICLE_SITE: Final = PlatformProfile(
    guidance=(
        "A plain description for a blog post: what the post explains and who it is for, in one or two "
        "sentences. Hashtags become tags, so use short lowercase topic words."
    ),
    inline_hashtags=False,
)
GENERIC: Final = PlatformProfile(
    guidance="Clear, friendly and informative. A short hook, a one sentence summary and a few relevant hashtags."
)

PROFILES: Final[dict[str, PlatformProfile]] = {
    "youtube": YOUTUBE,
    "linkedin": LINKEDIN,
    "instagram": INSTAGRAM,
    "facebook": FACEBOOK,
    "threads": THREADS,
    "x": X,
    "tiktok": TIKTOK,
    "devto": ARTICLE_SITE,
    "hashnode": ARTICLE_SITE,
    "wordpress": ARTICLE_SITE,
    "ghost": ARTICLE_SITE,
    "blogger": ARTICLE_SITE,
}


def profile_for(platform: str) -> PlatformProfile:
    return PROFILES.get(platform, GENERIC)
