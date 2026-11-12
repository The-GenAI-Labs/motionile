import re

from tests.unit.engine.ai.posts.support import CONTEXT, RecordingGuard, limits, material
from tests.unit.engine.ai.support import ScriptedClient, StaticPrompts

from motionile.engine.ai.articles import ArticleGenerator, ArticleOutput, ArticleRequest
from motionile.engine.ai.captions import Adjustment, CaptionGenerator, CaptionOutput, CaptionRequest
from motionile.engine.ai.captions.brand import (
    banned_found,
    brand_guard_text,
    brand_hashtags,
    brand_lines,
    without_banned,
)
from motionile.engine.ai.prompts.delimit import BOUNDARY_ANNOUNCEMENT_KEY
from motionile.engine.brand import BrandCopyRules
from motionile.engine.brand.banned_words import contains_banned

BOUNDARY = re.compile(r' boundary="([A-Za-z0-9_-]{22})"')


def rules(**overrides: object) -> BrandCopyRules:
    payload: dict[str, object] = {
        "tonePreset": "friendly",
        "toneNotes": "Warm and direct",
        "audience": "Junior developers",
        "niche": "Web basics",
        "language": "en",
        "defaultHashtags": ["webdev", "learn"],
        "bannedWords": ["cheap", "guaranteed results"],
        "endCard": {"enabled": True, "ctaText": "Follow for more", "url": "https://example.com/start"},
        **overrides,
    }
    return BrandCopyRules.model_validate(payload)


def caption_request(brand: BrandCopyRules | None) -> CaptionRequest:
    return CaptionRequest(material=material(cited=True), limits=limits(hashtag_max=4), context=CONTEXT, brand=brand)


def output(caption: str, hashtags: list[str] | None = None) -> CaptionOutput:
    return CaptionOutput.model_validate({"caption": caption, "hashtags": hashtags or ["http"]})


def captions(*script: CaptionOutput, guard: RecordingGuard | None = None) -> tuple[CaptionGenerator, ScriptedClient]:
    client = ScriptedClient(*script)
    return CaptionGenerator(client, StaticPrompts(), guard or RecordingGuard(), max_attempts=2), client


def user_texts(client: ScriptedClient, index: int = 0) -> list[str]:
    return [block for block in client.calls[index].user_blocks if isinstance(block, str)]


async def test_every_block_of_a_call_shares_one_boundary_announced_in_the_context() -> None:
    generator, client = captions(output("How a request travels."))

    await generator.generate(caption_request(rules()))

    blocks = user_texts(client)
    values = {match for block in blocks for match in BOUNDARY.findall(block)}
    assert len(values) == 1
    (value,) = values
    assert blocks[0].startswith("<context")
    assert f"{BOUNDARY_ANNOUNCEMENT_KEY}: {value}" in blocks[0]
    assert sum(1 for block in blocks if block.startswith("<context")) == 1


async def test_each_attempt_gets_a_fresh_boundary() -> None:
    generator, client = captions(output("Cheap tricks for requests."), output("How a request travels."))

    await generator.generate(caption_request(rules()))

    first = set(BOUNDARY.findall(user_texts(client, 0)[0]))
    second = set(BOUNDARY.findall(user_texts(client, 1)[0]))
    assert first
    assert second
    assert first != second


async def test_the_brand_profile_is_a_delimited_block_with_its_copy_rules() -> None:
    generator, client = captions(output("How a request travels."))

    await generator.generate(caption_request(rules()))

    (brand,) = [block for block in user_texts(client) if block.startswith("<brand_profile")]
    assert "tone: friendly" in brand
    assert "defaultHashtags: webdev, learn" in brand
    assert "bannedWords: cheap, guaranteed results" in brand
    assert "callToAction: Follow for more" in brand
    assert "https://example.com" not in brand


async def test_without_a_brand_there_is_no_brand_block_and_no_guard_call() -> None:
    guard = RecordingGuard()
    generator, client = captions(output("How a request travels."), guard=guard)

    await generator.generate(caption_request(None))

    assert not any(block.startswith("<brand_profile") for block in user_texts(client))
    assert guard.checked == []


async def test_brand_text_goes_through_the_input_guard() -> None:
    guard = RecordingGuard()
    generator, _ = captions(output("How a request travels."), guard=guard)

    await generator.generate(caption_request(rules()))

    ((checked, _, _),) = guard.checked
    assert "Warm and direct" in checked
    assert "Junior developers" in checked


async def test_a_banned_word_is_sent_back_and_the_retry_is_kept() -> None:
    generator, client = captions(output("Cheap tricks for requests."), output("How a request travels."))

    draft = await generator.generate(caption_request(rules()))

    assert len(client.calls) == 2
    issues = [block for block in user_texts(client, 1) if block.startswith("<issues")]
    assert issues
    assert "banned_word: cheap" in issues[0]
    assert draft.caption == "How a request travels."
    assert Adjustment.REGENERATED in draft.adjustments


async def test_code_removes_banned_words_the_model_kept_using() -> None:
    stubborn = output("Guaranteed results every time. A request goes from a browser to a server.", ["cheap"])
    generator, _ = captions(stubborn, stubborn)

    draft = await generator.generate(caption_request(rules()))

    assert not contains_banned(draft.text, ["cheap", "guaranteed results"])
    assert "A request goes from a browser to a server." in draft.caption
    assert Adjustment.BANNED_WORDS_REMOVED in draft.adjustments


async def test_default_hashtags_come_first() -> None:
    generator, _ = captions(output("How a request travels.", ["http", "webdev"]))

    draft = await generator.generate(caption_request(rules()))

    assert draft.hashtags == ["webdev", "learn", "http"]


def test_hashtags_merge_without_duplicates_or_banned_tags() -> None:
    merged = brand_hashtags(["WebDev", "cheap", "networking"], rules())

    assert merged == ["webdev", "learn", "networking"]


def test_sentences_with_banned_words_are_dropped() -> None:
    text = "This is cheap. This explains requests.\nGuaranteed  results here."

    assert without_banned(text, ["cheap", "guaranteed results"]) == "This explains requests."
    assert banned_found([text], ["cheap", "guaranteed results"]) == ["cheap", "guaranteed results"]


def test_brand_lines_skip_a_disabled_call_to_action() -> None:
    lines = brand_lines(rules(endCard={"enabled": False}))

    assert not any(line.startswith("callToAction") for line in lines)
    assert brand_guard_text(rules(endCard={"enabled": False})) == "Warm and direct\nJunior developers\nWeb basics"


def article_output(intro: str, tags: list[str] | None = None) -> ArticleOutput:
    return ArticleOutput.model_validate(
        {
            "title": "How a request travels",
            "excerpt": "A short tour of a web request.",
            "intro": intro,
            "sections": [],
            "takeaways": ["Requests follow a path."],
            "tags": tags or ["http"],
        }
    )


async def test_articles_end_with_the_brand_call_to_action_and_drop_banned_words() -> None:
    stubborn = article_output("A cheap way in. Requests travel from a browser to a server.", ["cheap", "http"])
    client = ScriptedClient(stubborn, stubborn)
    generator = ArticleGenerator(client, StaticPrompts(), RecordingGuard(), max_attempts=2)

    draft = await generator.generate(
        ArticleRequest(material=material(cited=True), limits=limits(hashtag_max=5), context=CONTEXT, brand=rules())
    )

    assert not contains_banned(draft.markdown, ["cheap", "guaranteed results"])
    assert "[Follow for more](https://example.com/start)" in draft.markdown
    assert draft.tags[:2] == ["webdev", "learn"]
    assert "cheap" not in draft.tags
    assert len(client.calls) == 2
    blocks = [block for block in client.calls[0].user_blocks if isinstance(block, str)]
    assert any(block.startswith("<brand_profile") for block in blocks)
