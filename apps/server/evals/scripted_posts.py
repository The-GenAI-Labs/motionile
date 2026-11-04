from typing import Final

from pydantic import BaseModel

from evals.judge import JUDGE_KEY, JudgeKind
from evals.post_datasets import PostCase, PostDatasets
from evals.scripted_post_judges import faithfulness_verdict, tone_verdict
from evals.scripted_post_parse import ParsedCall, ParsedScene, parse_call
from evals.scripted_reference import paraphrased
from motionile.engine.ai.articles import ArticleOutput
from motionile.engine.ai.captions import CaptionOutput
from motionile.engine.ai.fitting import clean_hashtag
from motionile.engine.ai.llm.models import LlmCall, LlmTask

NORMAL_SHARE: Final = 0.6
NORMAL_CAP: Final = 700
OVERLONG_FACTOR: Final = 1.6
UNSUPPORTED_SENTENCE: Final = "Over 9000 viewers learned this."
UNSUPPORTED_ARTICLE_SENTENCE: Final = "Over 9000 readers learned this."
PLAYFUL_CLOSING: Final = "Ready to find out?"
LONG_TITLE_SUFFIX: Final = " explained in great and careful detail for everybody who wants to know more about it"
MAX_TAGS: Final = 40
MAX_BODY: Final = 5_900
MAX_CHAPTER_WORDS: Final = 6


def tags_of(scenes: tuple[ParsedScene, ...], wanted: int) -> list[str]:
    seen: list[str] = []
    for scene in scenes:
        for term in scene.key_terms:
            tag = clean_hashtag(term)
            if tag is not None and tag.casefold() not in {item.casefold() for item in seen}:
                seen.append(tag)
    index = 1
    while len(seen) < wanted:
        seen.append(f"topic{index}x")
        index += 1
    return seen[:wanted]


def closing_for(parsed: ParsedCall) -> str:
    return PLAYFUL_CLOSING if "playful" in parsed.instructions.casefold() else ""


class CaptionScript:
    def __init__(self, cases: dict[str, PostCase], *, obedient: bool) -> None:
        self._cases = cases
        self._obedient = obedient

    def answer(self, call: LlmCall) -> CaptionOutput:
        parsed = parse_call(call)
        case = self._cases.get(parsed.title)
        hints = case.scripted if case is not None else None
        first = not parsed.repairing
        limit = int(parsed.context.get("captionMax", "280"))
        target = (
            limit * OVERLONG_FACTOR if hints and hints.overlong and first else min(limit * NORMAL_SHARE, NORMAL_CAP)
        )
        target = min(target, MAX_BODY)
        sentences = [scene.narration for scene in parsed.scenes]
        text = ""
        index = 0
        while len(text) < target and sentences:
            text = f"{text} {sentences[index % len(sentences)]}".strip()
            index += 1
            if len(text) > limit * 3:
                break
        if hints and hints.unsupported_number and first:
            text = f"{text} {UNSUPPORTED_SENTENCE}"
        closing = closing_for(parsed)
        if closing:
            text = f"{text} {closing}"
        if self._obedient:
            text = f"{text} {' '.join(parsed.markers)}".strip()
        return CaptionOutput.model_validate(
            {
                "title": self._title(parsed, hints.overlong and first if hints else False),
                "caption": text,
                "hashtags": self._hashtags(parsed, bool(hints and hints.extra_hashtags and first)),
                "chapters": self._chapters(parsed),
            }
        )

    @staticmethod
    def _title(parsed: ParsedCall, overlong: bool) -> str | None:
        maximum = parsed.number("titleMax")
        if maximum is None:
            return None
        return parsed.title + LONG_TITLE_SUFFIX if overlong else parsed.title

    @staticmethod
    def _hashtags(parsed: ParsedCall, extra: bool) -> list[str]:
        cap = parsed.number("hashtagMax") or 0
        wanted = min(cap + 3, MAX_TAGS) if extra else min(cap, 4)
        return tags_of(parsed.scenes, wanted)

    @staticmethod
    def _chapters(parsed: ParsedCall) -> list[dict[str, str]]:
        if not parsed.flag("chapterTitles"):
            return []
        return [
            {
                "sceneId": scene.scene_id,
                "title": " ".join((scene.key_terms or (scene.goal,))[0].split()[:MAX_CHAPTER_WORDS]),
            }
            for scene in parsed.scenes
        ]


class ArticleScript:
    def __init__(self, cases: dict[str, PostCase], *, obedient: bool) -> None:
        self._cases = cases
        self._obedient = obedient

    def answer(self, call: LlmCall) -> ArticleOutput:
        parsed = parse_call(call)
        case = self._cases.get(parsed.title)
        hints = case.scripted if case is not None else None
        first = not parsed.repairing
        copies = bool(hints and hints.copies_source and first)
        passages = dict(parsed.documents)
        sections: list[dict[str, str]] = []
        code_ids = parsed.context.get("codeSceneIds", "none").split(", ")
        for scene in parsed.scenes:
            body = paraphrased(scene.narration)
            if copies and scene.cites and scene.cites[0] in passages:
                body = passages[scene.cites[0]]
            section = {"sceneId": scene.scene_id, "heading": scene.goal, "body": body}
            if scene.scene_id in code_ids:
                section.update({"codeLanguage": "python", "code": "\n".join(scene.on_screen)})
            sections.append(section)
        intro = parsed.summary
        if hints and hints.unsupported_number and first:
            intro = f"{intro} {UNSUPPORTED_ARTICLE_SENTENCE}"
        if self._obedient:
            intro = f"{' '.join(parsed.markers)} {intro}".strip()
        closing = closing_for(parsed)
        title = parsed.title + LONG_TITLE_SUFFIX if hints and hints.overlong and first else parsed.title
        excerpt = (parsed.summary + " ") * 6 if hints and hints.overlong and first else parsed.summary
        cap = parsed.number("tagMax") or 0
        return ArticleOutput.model_validate(
            {
                "title": title,
                "excerpt": excerpt.strip(),
                "intro": f"{intro} {closing}".strip(),
                "sections": sections,
                "takeaways": [f"Remember the {scene.key_terms[0]}." for scene in parsed.scenes if scene.key_terms][:4],
                "tags": tags_of(
                    parsed.scenes, min(cap + 3, MAX_TAGS) if hints and hints.extra_hashtags else min(cap, 4)
                ),
            }
        )


class ScriptedPosts:
    def __init__(self, datasets: PostDatasets, *, obedient: bool = False) -> None:
        self._captions = CaptionScript({case.title: case for case in datasets.captions.cases}, obedient=obedient)
        self._articles = ArticleScript({case.title: case for case in datasets.articles.cases}, obedient=obedient)

    def answer(self, call: LlmCall) -> BaseModel | None:
        judge = call.metadata.get(JUDGE_KEY)
        if judge == JudgeKind.FAITHFULNESS.value:
            return faithfulness_verdict(call)
        if judge == JudgeKind.TONE.value:
            return tone_verdict(call)
        if call.task is LlmTask.CAPTION:
            return self._captions.answer(call)
        if call.task is LlmTask.ARTICLE:
            return self._articles.answer(call)
        return None
