import pytest
from tests.unit.engine.ai.formats.support import BoardDraft, ClaimDraft, SceneDraft, board

from motionile.engine.ai.claims import ClaimInputs, QuoteInput, endorsement_terms, unsupported_endorsements
from motionile.engine.ai.formats.claims_check import validate_claims, validate_quotes

CHUNK = "0199eb00-0000-7000-8000-00000000c001"
USER = "Promote Brewly. It brews in 12 hours and the kit costs 1,499 rupees."
INPUTS = ClaimInputs(
    user_text=USER,
    chunks={CHUNK: "Lab tests found the filter lasts 400 brews."},
    web={"https://example.org/review": "The kit won the 2025 Kitchen Award."},
)
HOOK = SceneDraft("hook", "Mornings are slow.", ["Slow mornings"])
CTA = SceneDraft("cta", "Shop the kit.", ["Shop the kit"])


def claim_codes(*claims: ClaimDraft, scenes: tuple[SceneDraft, ...] = (HOOK, CTA), enforce: bool = False) -> list[str]:
    storyboard = board(BoardDraft(scenes, claims=claims))
    return [issue.code.value for issue in validate_claims(storyboard, INPUTS, enforce_coverage=enforce)]


def test_claims_supported_by_their_sources_pass() -> None:
    assert (
        claim_codes(
            ClaimDraft("time", "Brews in 12 hours.", ["hook"]),
            ClaimDraft("price", "Costs 1499 rupees.", ["cta"]),
            ClaimDraft("filter", "The filter lasts 400 brews.", ["hook"], "knowledge_chunk", CHUNK.upper()),
            ClaimDraft("award", "It won the 2025 Kitchen Award.", ["cta"], "web_source", "https://example.org/review"),
        )
        == []
    )


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        (ClaimDraft("time", "Brews in 8 hours.", ["hook"]), "claim_unsupported"),
        (ClaimDraft("award", "An award-winning kit.", ["hook"]), "claim_unsupported"),
        (ClaimDraft("filter", "Lasts 900 brews.", ["hook"], "knowledge_chunk", CHUNK), "claim_unsupported"),
        (
            ClaimDraft("filter", "Lasts 400 brews.", ["hook"], "knowledge_chunk", "unknown-chunk"),
            "claim_source_unknown",
        ),
        (
            ClaimDraft("web", "Won an award.", ["hook"], "web_source", "https://example.org/other"),
            "claim_source_unknown",
        ),
        (
            ClaimDraft("time", "Brews in 12 hours.", ["hook"], "web_source", "https://example.org/review"),
            "claim_unsupported",
        ),
    ],
)
def test_unsupported_and_unknown_claims_are_reported(claim: ClaimDraft, expected: str) -> None:
    assert claim_codes(claim) == [expected]


def test_the_claim_issue_names_the_claim_but_never_repeats_user_text() -> None:
    storyboard = board(BoardDraft((HOOK, CTA), claims=[ClaimDraft("time", "Brews in 8 hours.", ["hook"])]))

    (issue,) = validate_claims(storyboard, INPUTS)

    assert issue.detail == {"claimId": "time", "figures": 1, "terms": ""}
    assert "Brewly" not in issue.message
    assert "8 hours" not in issue.message


def test_coverage_is_only_enforced_when_asked() -> None:
    invented = SceneDraft("hook", "Loved by 10,000 customers.", ["10,000 fans"])

    assert claim_codes(scenes=(invented, CTA)) == []
    assert claim_codes(scenes=(invented, CTA), enforce=True) == ["claim_unsupported", "claim_missing"]


def test_a_supported_figure_still_needs_a_claim_that_lists_its_scene() -> None:
    stated = SceneDraft("time", "It brews in 12 hours.", ["12 hours"])

    assert claim_codes(scenes=(HOOK, stated, CTA), enforce=True) == ["claim_missing"]
    assert (
        claim_codes(ClaimDraft("time", "Brews in 12 hours.", ["time"]), scenes=(HOOK, stated, CTA), enforce=True) == []
    )


def test_allowed_numbers_neither_need_support_nor_a_claim() -> None:
    stated = SceneDraft("time", "Ready in 30 seconds of setup.", ["Step 2"])
    storyboard = board(BoardDraft((HOOK, stated, CTA)))

    assert validate_claims(storyboard, INPUTS, enforce_coverage=True, extra_numbers={"30", "2"}) == []


@pytest.mark.parametrize(
    ("text", "terms"),
    [
        ("An award-winning kit", {"award"}),
        ("The #1 cold brew", {"number-one"}),
        ("Top-rated by baristas", {"top-rated"}),
        ("Five-star brews", {"star-rating"}),
        ("Trusted by cafes", {"trusted-by"}),
        ("Read the glowing reviews", {"reviews"}),
        ("Customers say it is great", {"customers-say"}),
        ("Clinically proven", {"proven"}),
        ("Guaranteed fresh", {"guaranteed"}),
        ("The world\u2019s first kit", {"first-ever"}),
        ("Industry-leading taste", {"market-leading"}),
        ("A BEST\u2011SELLING kit", {"best-selling"}),
        ("Review your changes before you push", set[str]()),
        ("The best way to brew", set[str]()),
    ],
)
def test_endorsement_terms_are_detected_without_flagging_plain_words(text: str, terms: set[str]) -> None:
    assert endorsement_terms(text) == terms


def test_an_endorsement_from_the_user_input_is_supported() -> None:
    assert unsupported_endorsements("An award-winning kit", "Our kit is award-winning.") == []
    assert unsupported_endorsements("An award-winning kit", "Our kit is new.") == ["award"]


QUOTE_INPUTS = ClaimInputs(
    user_text="Make a testimonial card.",
    quotes=(
        QuoteInput("The onboarding took us ten minutes, not ten days.", "Priya Nair"),
        QuoteInput("Support answered before I finished my coffee.", "Daniel Okafor"),
    ),
)


def quote_reasons(*scenes: SceneDraft, inputs: ClaimInputs = QUOTE_INPUTS, quotes_only: bool = True) -> list[str]:
    storyboard = board(BoardDraft(scenes, video_type="quote-card"))
    return [str(issue.detail["reason"]) for issue in validate_quotes(storyboard, inputs, quotes_only=quotes_only)]


def test_quotes_shown_word_for_word_with_their_speaker_pass() -> None:
    priya = SceneDraft("priya", "In her words.", ['"The onboarding took us ten minutes, not ten days."', "Priya Nair"])
    split = SceneDraft(
        "split",
        "Daniel Okafor on support.",
        ["\u201cSupport answered before\u201d", "\u201cI finished my coffee.\u201d"],
    )

    assert quote_reasons(priya, split) == []


def test_a_paraphrased_quote_and_a_missing_speaker_are_reported() -> None:
    paraphrase = SceneDraft("p", "Words.", ['"Onboarding took only ten minutes for us."', "Priya Nair"])
    unnamed = SceneDraft("u", "Words.", ['"Support answered before I finished my coffee."'])
    misspelled = SceneDraft("m", "Words.", ['"Support answered before I finished my coffee."', "Dan Okafor"])

    assert quote_reasons(paraphrase, unnamed) == ["text", "speaker"]
    assert quote_reasons(SceneDraft("first", "Hi."), misspelled) == ["speaker"]


def test_short_quoted_labels_are_not_quotations() -> None:
    labels = SceneDraft("labels", "Press the button.", ['Press "Save"', '"Export now"'])

    assert quote_reasons(labels, SceneDraft("end", "Done.")) == []


def test_outside_quote_formats_a_quotation_must_come_from_the_input() -> None:
    inputs = ClaimInputs(user_text='Our founder says "coffee should be simple and slow".')
    sourced = SceneDraft("a", "Words.", ['"coffee should be simple and slow"'])
    invented = SceneDraft("b", "Words.", ['"best coffee I have ever had"'])

    assert quote_reasons(sourced, invented, inputs=inputs, quotes_only=False) == ["text"]
