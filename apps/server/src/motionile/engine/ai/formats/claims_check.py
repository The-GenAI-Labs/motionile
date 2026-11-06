import re
from collections.abc import Collection, Mapping
from typing import Final

from motionile.engine.ai.claims import (
    ClaimInputs,
    comparable_text,
    endorsement_terms,
    numbers_in,
    unsupported_endorsements,
    unsupported_numbers,
)
from motionile.engine.ai.formats.structure import content_scenes, scene_text
from motionile.engine.ai.storyboard import StoryboardIssue, StoryboardIssueCode, StoryboardScene
from motionile.engine.ai.storyboard_v3 import Claim, ClaimSource, StoryboardV3

QUOTED_SPAN: Final = re.compile(r'"([^"]+)"')
MIN_QUOTE_WORDS: Final = 3


def reference_key(value: str) -> str:
    return value.strip().casefold()


def keyed(texts: Mapping[str, str]) -> dict[str, str]:
    return {reference_key(reference): text for reference, text in texts.items()}


def claim_corpus(claim: Claim, inputs: ClaimInputs) -> str | None:
    if claim.source is ClaimSource.USER_INPUT:
        return inputs.user_text
    texts = keyed(inputs.chunks if claim.source is ClaimSource.KNOWLEDGE_CHUNK else inputs.web)
    return texts.get(reference_key(claim.source_ref or ""))


def claim_support_issues(claim: Claim, inputs: ClaimInputs, extra: Collection[str]) -> list[StoryboardIssue]:
    corpus = claim_corpus(claim, inputs)
    if corpus is None:
        return [
            StoryboardIssue(
                code=StoryboardIssueCode.CLAIM_SOURCE_UNKNOWN,
                message=f"Claim {claim.id} cites a {claim.source.value} that was not provided for this video",
                detail={"claimId": claim.id, "source": claim.source.value},
            )
        ]
    numbers = unsupported_numbers(claim.text, corpus, extra)
    terms = unsupported_endorsements(claim.text, corpus)
    if not numbers and not terms:
        return []
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.CLAIM_UNSUPPORTED,
            message=(
                f"Claim {claim.id} is not supported by its {claim.source.value}: "
                f"{len(numbers)} figure(s) and {len(terms)} endorsement term(s) are not in the source"
                + (f" ({', '.join(terms)})" if terms else "")
            ),
            detail={"claimId": claim.id, "figures": len(numbers), "terms": ",".join(terms)},
        )
    ]


def scene_support_issues(
    scene: StoryboardScene, inputs: ClaimInputs, extra: Collection[str], covered: Collection[str]
) -> list[StoryboardIssue]:
    text = scene_text(scene)
    corpus = inputs.corpus
    numbers = unsupported_numbers(text, corpus, extra)
    terms = unsupported_endorsements(text, corpus)
    issues: list[StoryboardIssue] = []
    if numbers or terms:
        issues.append(
            StoryboardIssue(
                code=StoryboardIssueCode.CLAIM_UNSUPPORTED,
                scene_id=scene.id,
                message=(
                    f"Scene {scene.id} states {len(numbers)} figure(s) and {len(terms)} endorsement term(s) that "
                    "are not in the user's input or the provided sources" + (f" ({', '.join(terms)})" if terms else "")
                ),
                detail={"figures": len(numbers), "terms": ",".join(terms)},
            )
        )
    signals = (numbers_in(text) - set(extra)) or endorsement_terms(text)
    if signals and scene.id not in covered:
        issues.append(
            StoryboardIssue(
                code=StoryboardIssueCode.CLAIM_MISSING,
                scene_id=scene.id,
                message=f"Scene {scene.id} makes a factual or promotional claim that the claim list does not record",
            )
        )
    return issues


def validate_claims(
    storyboard: StoryboardV3,
    inputs: ClaimInputs,
    *,
    enforce_coverage: bool = False,
    extra_numbers: Collection[str] = (),
) -> list[StoryboardIssue]:
    extra = {*extra_numbers, *inputs.allowed_numbers}
    issues = [issue for claim in storyboard.claims for issue in claim_support_issues(claim, inputs, extra)]
    if not enforce_coverage:
        return issues
    covered = {scene_id for claim in storyboard.claims for scene_id in claim.scene_ids}
    for scene in content_scenes(storyboard):
        issues.extend(scene_support_issues(scene, inputs, extra, covered))
    return issues


def quoted_spans(scene: StoryboardScene) -> list[str]:
    lines = [comparable_text(item) for item in scene_text(scene).split("\n")]
    spans = [match[1].strip() for line in lines for match in QUOTED_SPAN.finditer(line)]
    return [span for span in spans if len(span.split()) >= MIN_QUOTE_WORDS]


def quote_problem(span: str, scene_body: str, inputs: ClaimInputs, *, quotes_only: bool) -> str | None:
    matches = [quote for quote in inputs.quotes if span in comparable_text(quote.text)]
    if matches:
        return None if any(comparable_text(quote.speaker) in scene_body for quote in matches) else "speaker"
    if quotes_only or span not in comparable_text(inputs.corpus):
        return "text"
    return None


def validate_quotes(storyboard: StoryboardV3, inputs: ClaimInputs, *, quotes_only: bool) -> list[StoryboardIssue]:
    issues: list[StoryboardIssue] = []
    for scene in content_scenes(storyboard):
        body = comparable_text(scene_text(scene))
        problems = sorted(
            {
                problem
                for span in quoted_spans(scene)
                if (problem := quote_problem(span, body, inputs, quotes_only=quotes_only)) is not None
            }
        )
        if problems:
            issues.append(
                StoryboardIssue(
                    code=StoryboardIssueCode.QUOTE_UNSUPPORTED,
                    scene_id=scene.id,
                    message=(
                        f"Scene {scene.id} shows a quotation that is not word for word from the user's input "
                        "or does not name its speaker exactly as given"
                    ),
                    detail={"reason": ",".join(problems)},
                )
            )
    return issues
