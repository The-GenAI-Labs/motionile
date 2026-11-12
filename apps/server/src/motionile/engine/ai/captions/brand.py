from collections.abc import Iterable, Sequence
from typing import Final

from motionile.engine.ai.claims import filter_sentences
from motionile.engine.brand import BrandCopyRules
from motionile.engine.brand.banned_words import contains_banned, find_banned

MAX_NOTES_CHARS: Final = 500
NONE: Final = "none"


def banned_words_of(rules: BrandCopyRules | None) -> tuple[str, ...]:
    return tuple(rules.banned_words) if rules is not None else ()


def banned_found(texts: Iterable[str], words: Sequence[str]) -> list[str]:
    if not words:
        return []
    found: dict[str, None] = {}
    for text in texts:
        for match in find_banned(text, words):
            found.setdefault(match.word, None)
    return list(found)


def without_banned(text: str, words: Sequence[str]) -> str:
    if not words or not contains_banned(text, words):
        return text
    return filter_sentences(text, lambda sentence: not contains_banned(sentence, words))


def first_clean(candidates: Iterable[str | None], words: Sequence[str]) -> str | None:
    for candidate in candidates:
        if candidate and not contains_banned(candidate, words):
            return candidate
    return None


def without_banned_words(text: str, words: Sequence[str]) -> str:
    kept = [word for word in text.split() if not contains_banned(word, words)]
    return " ".join(kept)


def brand_hashtags(model_tags: Sequence[str], rules: BrandCopyRules | None) -> list[str]:
    defaults = list(rules.default_hashtags) if rules is not None else []
    words = banned_words_of(rules)
    seen: set[str] = set()
    merged: list[str] = []
    for tag in [*defaults, *model_tags]:
        key = tag.casefold()
        if key in seen or contains_banned(tag, words):
            continue
        seen.add(key)
        merged.append(tag)
    return merged


def brand_lines(rules: BrandCopyRules) -> list[str]:
    lines = [f"tone: {rules.tone_preset}", f"language: {rules.language}"]
    if rules.tone_notes:
        lines.append(f"toneNotes: {rules.tone_notes[:MAX_NOTES_CHARS]}")
    if rules.audience:
        lines.append(f"audience: {rules.audience}")
    if rules.niche:
        lines.append(f"niche: {rules.niche}")
    lines.append(f"defaultHashtags: {', '.join(rules.default_hashtags) or NONE}")
    lines.append(f"bannedWords: {', '.join(rules.banned_words) or NONE}")
    card = rules.end_card
    if card.enabled and card.cta_text:
        lines.append(f"callToAction: {card.cta_text}")
    return lines


def brand_guard_text(rules: BrandCopyRules | None) -> str | None:
    if rules is None:
        return None
    parts = [rules.tone_notes, rules.audience, rules.niche]
    if rules.end_card.enabled:
        parts.append(rules.end_card.cta_text)
    text = "\n".join(part for part in parts if part)
    return text or None
