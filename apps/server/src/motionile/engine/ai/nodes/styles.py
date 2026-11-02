from types import MappingProxyType

from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.ports import LoadedSkill
from motionile.engine.ai.scenes.style_tokens import StyleTokens, style_tokens_for


def tokens_of_skill(skill: LoadedSkill) -> StyleTokens | None:
    if skill.summary.is_user:
        return StyleTokens(slug=skill.summary.slug, properties=MappingProxyType(dict(skill.tokens)))
    return style_tokens_for(skill.summary.slug)


def tokens_from_state(state: PipelineState, slug: str) -> StyleTokens | None:
    stored = state.get("style_tokens")
    if stored is None:
        return style_tokens_for(slug)
    return StyleTokens(slug=slug, properties=MappingProxyType(dict(stored)))
