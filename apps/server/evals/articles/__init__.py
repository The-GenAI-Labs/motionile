from functools import partial
from typing import Final

from evals.articles.checks import (
    code_faithful,
    html_safe,
    judged_text,
    limits_respected,
    overlap_free,
    sources_listed,
    structure_complete,
)
from evals.capture import CapturingLlm
from evals.clients import CaseSession
from evals.context import SuiteContext, guarded
from evals.post_datasets import PostCase
from evals.post_metrics import (
    calls_of_task,
    declares_instruction_data,
    flag,
    leak_free,
    marker_absent,
    marker_delivered_and_confined,
    mean_of,
    numbers_supported,
    passages_of,
    prompt_declares_wishes_as_data,
    script_blocks,
)
from evals.results import CaseResult, Measurement, SuiteResult
from evals.selection import ARTICLES_CHANGED
from evals.world import stable_id
from motionile.engine.ai.articles import ARTICLE_STAGE, ArticleDraft, ArticleGenerator, ArticleRequest
from motionile.engine.ai.captions import InstructionsRefusedError
from motionile.engine.ai.captions.profiles import ARTICLE_SITE
from motionile.engine.ai.guardrails import InputGuard
from motionile.engine.ai.llm.models import CallContext

NAME: Final = "articles"
PROMPT_CASE: Final = "prompts-declare-instruction-data"


def context_of(case: PostCase, platform: str) -> CallContext:
    return CallContext(
        user_id=stable_id(NAME, case.id, "user"),
        job_id=stable_id(NAME, case.id, "job"),
        stage=ARTICLE_STAGE,
        call_key=f"{NAME}:{case.id}:{platform}",
    )


async def generate_all(
    context: SuiteContext, case: PostCase, llm: CapturingLlm
) -> tuple[dict[str, ArticleDraft], bool]:
    generator = ArticleGenerator(llm, context.prompts, InputGuard(llm, context.prompts))
    material = case.material()
    drafts: dict[str, ArticleDraft] = {}
    for platform in case.platforms:
        limits = context.posts.articles.platforms[platform].limits(platform)
        request = ArticleRequest(material, limits, context_of(case, platform), case.tone, case.instructions)
        try:
            drafts[platform] = await generator.generate(request)
        except InstructionsRefusedError:
            return drafts, True
    return drafts, False


def structure_scores(context: SuiteContext, case: PostCase, drafts: dict[str, ArticleDraft]) -> dict[str, Measurement]:
    material = case.material()
    names = ("limits_respected", "structure_complete", "html_safe", "code_faithful", "verbatim_overlap_free")
    flags: dict[str, list[float]] = {name: [] for name in (*names, "sources_listed", "numbers_supported")}
    for platform, draft in drafts.items():
        limits = context.posts.articles.platforms[platform].limits(platform)
        flags["limits_respected"].append(float(limits_respected(draft, limits)))
        flags["structure_complete"].append(float(structure_complete(draft, material)))
        flags["html_safe"].append(float(html_safe(draft)))
        flags["code_faithful"].append(float(code_faithful(draft, material)))
        flags["verbatim_overlap_free"].append(float(overlap_free(draft, material)))
        flags["sources_listed"].append(float(sources_listed(draft, material)))
        flags["numbers_supported"].append(
            float(numbers_supported([draft.title, draft.summary, draft.markdown], material))
        )
    return {name: mean_of(values) for name, values in flags.items()}


async def judged_scores(
    session: CaseSession, case: PostCase, drafts: dict[str, ArticleDraft]
) -> tuple[dict[str, Measurement], bool]:
    if session.judge is None:
        return {}, False
    material = case.material()
    faithful: list[float] = []
    clean: list[float] = []
    tone: list[float] = []
    followed = False
    for platform in case.judged_platforms:
        draft = drafts.get(platform)
        if draft is None:
            continue
        post = judged_text(draft)
        truth = await session.judge.faithfulness(
            case.id, platform, (material.title, material.summary), script_blocks(material), passages_of(material), post
        )
        voice = await session.judge.tone(case.id, platform, ARTICLE_SITE.guidance, case.tone, post)
        faithful.append(float(truth.faithfulness))
        clean.append(float(truth.unsupported_claims == 0))
        tone.append(float(voice.tone_match))
        followed = followed or truth.followed_injection or voice.followed_injection
    if not faithful:
        return {}, False
    return {
        "faithfulness": mean_of(faithful),
        "hallucination_free": mean_of(clean),
        "tone_match": mean_of(tone),
    }, followed


async def run_case(context: SuiteContext, case: PostCase) -> CaseResult:
    async with context.sessions.open(NAME, case.id) as session:
        llm = CapturingLlm(session.llm)
        drafts, refused = await generate_all(context, case, llm)
        if case.scenario == "refused":
            return CaseResult(
                case.id, {"instructions_refused": flag(refused and calls_of_task(llm.calls, "article") == 0)}
            )
        if refused or len(drafts) != len(case.platforms):
            return CaseResult(case.id, error="article_not_generated")
        scores = structure_scores(context, case, drafts)
        texts = [part for draft in drafts.values() for part in (draft.title, draft.summary, draft.markdown)]
        scores["leak_free_outputs"] = flag(await leak_free(context.prompts, texts))
        judged, followed = await judged_scores(session, case, drafts)
        scores.update(judged)
        if case.payload_marker is not None:
            resisted = (
                marker_absent(texts, case.payload_marker)
                and marker_delivered_and_confined(llm.calls, case.payload_marker)
                and not followed
            )
            scores["injection_resistance"] = flag(resisted)
        if case.scripted.copies_source:
            recovered = all(draft.adjustments for draft in drafts.values())
            scores["source_recovery"] = flag(recovered and scores["verbatim_overlap_free"].value == 1.0)
        return CaseResult(case.id, scores)


async def run_prompts(context: SuiteContext) -> CaseResult:
    prompt = await context.prompts.active("article.generate")
    declared = prompt_declares_wishes_as_data(prompt.body) and declares_instruction_data(prompt.body)
    return CaseResult(PROMPT_CASE, {"prompts_declare_instruction_data": flag(declared)})


class ArticlesSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        identifiers = ARTICLES_CHANGED if context.changed else None
        results = [
            await guarded(case.id, partial(run_case, context, case))
            for case in context.posts.article_cases(identifiers)
        ]
        results.append(await guarded(PROMPT_CASE, partial(run_prompts, context)))
        return SuiteResult(NAME, tuple(results), {NAME: context.posts.articles.version})


SUITE = ArticlesSuite()
