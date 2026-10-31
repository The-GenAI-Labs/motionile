import re
from collections.abc import Callable
from itertools import pairwise

import pytest

from motionile.engine.ai.rag import ChunkingConfig, DocumentBlock, chunk_blocks, chunk_markdown, estimate_tokens

SENTENCE = "The tide rises and falls twice a day along most coasts of the world. "


def paragraph(sentences: int, tag: str = "") -> str:
    return "".join(f"{tag}{SENTENCE}" for _ in range(sentences)).strip()


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


def test_an_empty_document_has_no_chunks() -> None:
    assert chunk_markdown("") == ()
    assert chunk_blocks([]) == ()


def test_a_short_document_is_one_chunk_with_its_heading_path() -> None:
    chunks = chunk_markdown("# Tides\n\n## Causes\n\nThe Moon pulls on the sea.")

    assert len(chunks) == 1
    assert chunks[0].position == 0
    assert chunks[0].heading == "Tides > Causes"
    assert chunks[0].text == "# Tides\n\n## Causes\n\nThe Moon pulls on the sea."
    assert chunks[0].token_count == estimate_tokens(chunks[0].text)


def test_chunks_respect_the_target_size() -> None:
    text = "# Title\n\n" + "\n\n".join(paragraph(5, f"p{index} ") for index in range(40))

    chunks = chunk_markdown(text)

    assert len(chunks) > 3
    assert all(chunk.token_count <= 500 + 10 for chunk in chunks)
    assert [chunk.position for chunk in chunks] == list(range(len(chunks)))


def test_consecutive_chunks_overlap_by_about_fifteen_percent() -> None:
    paragraphs = [f"Paragraph {index} " + paragraph(2) for index in range(60)]

    chunks = chunk_markdown("# Doc\n\n" + "\n\n".join(paragraphs))

    assert len(chunks) > 3
    for previous, current in pairwise(chunks):
        previous_paragraphs = previous.text.split("\n\n")
        current_paragraphs = current.text.split("\n\n")
        shared = [item for item in current_paragraphs if item in previous_paragraphs]
        assert shared, "chunks must share their boundary paragraph"
        overlap_tokens = sum(estimate_tokens(item) for item in shared)
        assert overlap_tokens <= ChunkingConfig().overlap_tokens


def test_overlap_can_be_disabled() -> None:
    paragraphs = [f"Paragraph {index} " + paragraph(2) for index in range(40)]

    chunks = chunk_markdown("\n\n".join(paragraphs), ChunkingConfig(overlap_ratio=0.0))

    seen: set[str] = set()
    for chunk in chunks:
        for item in chunk.text.split("\n\n"):
            assert item not in seen
            seen.add(item)


def test_every_paragraph_is_covered_exactly_once_without_overlap() -> None:
    paragraphs = [f"Paragraph number {index}. " + paragraph(3) for index in range(30)]

    chunks = chunk_markdown("\n\n".join(paragraphs), ChunkingConfig(overlap_ratio=0.0))

    joined = "\n\n".join(chunk.text for chunk in chunks)
    for item in paragraphs:
        assert joined.count(item) == 1


def test_headings_travel_with_their_chunks() -> None:
    sections = [
        f"## Section {index}\n\n" + "\n\n".join(paragraph(4, f"s{index} ") for _ in range(6)) for index in range(4)
    ]

    chunks = chunk_markdown("# Book\n\n" + "\n\n".join(sections))

    assert chunks[0].heading == "Book > Section 0"
    for chunk in chunks:
        assert chunk.heading is not None
        assert chunk.heading.startswith("Book")
    headed = {chunk.heading for chunk in chunks}
    assert {"Book > Section 0", "Book > Section 1", "Book > Section 2", "Book > Section 3"} <= headed


def test_a_chunk_never_ends_with_a_dangling_heading() -> None:
    sections = [f"## Section {index}\n\n" + paragraph(36, f"s{index} ") for index in range(6)]

    chunks = chunk_markdown("\n\n".join(sections))

    for chunk in chunks:
        assert not re.search(r"(?m)^#{1,6} [^\n]+\Z", chunk.text)


def test_small_sections_are_merged_instead_of_emitted_alone() -> None:
    sections = [f"## Item {index}\n\nShort note {index}." for index in range(10)]

    chunks = chunk_markdown("\n\n".join(sections))

    assert len(chunks) == 1
    assert chunks[0].heading == "Item 0"


def test_a_new_section_starts_a_new_chunk_once_the_current_one_is_big_enough() -> None:
    first = "## First\n\n" + "\n\n".join(paragraph(4, f"a{index} ") for index in range(4))
    second = "## Second\n\nBody of the second section."

    chunks = chunk_markdown(f"{first}\n\n{second}")

    assert chunks[-1].heading == "Second"
    assert "Body of the second section." in chunks[-1].text
    assert "a3" not in chunks[-1].text


def test_code_fences_are_never_split() -> None:
    code_lines = "\n".join(f"    value_{index} = compute({index})" for index in range(60))
    text = f"# Code\n\n{paragraph(20)}\n\n```python\n{code_lines}\n```\n\n{paragraph(20)}"

    chunks = chunk_markdown(text)

    holders = [chunk for chunk in chunks if "value_0 = compute(0)" in chunk.text]
    assert holders
    for chunk in chunks:
        assert chunk.text.count("```") % 2 == 0
    assert any("value_59 = compute(59)" in chunk.text for chunk in holders)


def test_an_oversized_code_block_is_split_into_balanced_fences() -> None:
    code_lines = "\n".join(f"value_{index} = compute({index})  # padding padding padding" for index in range(800))
    config = ChunkingConfig(target_tokens=200, max_code_tokens=400)

    chunks = chunk_markdown(f"```rust\n{code_lines}\n```", config)

    assert len(chunks) > 3
    recovered: list[str] = []
    for chunk in chunks:
        assert chunk.text.startswith("```rust\n")
        assert chunk.text.endswith("\n```")
        assert chunk.text.count("```") == 2
        recovered.extend(chunk.text.split("\n")[1:-1])
    assert [line for line in recovered if line] == code_lines.split("\n")


def test_a_giant_paragraph_is_split_at_sentences() -> None:
    chunks = chunk_markdown(paragraph(200), ChunkingConfig(overlap_ratio=0.0))

    assert len(chunks) > 3
    for chunk in chunks:
        assert chunk.text.endswith("world.")
        assert chunk.token_count <= 500


def test_text_without_spaces_is_still_split() -> None:
    blob = "x" * 20_000

    chunks = chunk_markdown(blob, ChunkingConfig(overlap_ratio=0.0))

    assert len(chunks) > 5
    assert "".join("".join(chunk.text.split()) for chunk in chunks) == blob
    assert all(chunk.token_count <= 500 for chunk in chunks)


def test_cjk_and_devanagari_text_is_split_on_sentence_marks() -> None:
    sentence = "\u6f6e\u6c50\u662f\u7531\u6708\u4eae\u7684\u5f15\u529b\u5f15\u8d77\u7684\u3002"
    hindi = "\u091c\u094d\u091e\u093e\u0928 \u0936\u0915\u094d\u0924\u093f \u0939\u0948\u0964 "

    cjk_chunks = chunk_markdown(sentence * 400, ChunkingConfig(overlap_ratio=0.0))
    hindi_chunks = chunk_markdown(hindi * 400, ChunkingConfig(overlap_ratio=0.0))

    assert len(cjk_chunks) > 1
    assert len(hindi_chunks) > 1
    assert all(chunk.text.endswith("\u3002") for chunk in cjk_chunks)
    assert all(chunk.text.endswith("\u0964") for chunk in hindi_chunks)


def test_output_is_deterministic() -> None:
    text = "# A\n\n" + "\n\n".join(paragraph(6, f"x{index} ") for index in range(30))

    assert chunk_markdown(text) == chunk_markdown(text)


def test_blocks_from_other_formats_chunk_the_same_way() -> None:
    blocks = [
        DocumentBlock("heading", "Tides", 1),
        DocumentBlock("paragraph", paragraph(3)),
        DocumentBlock("heading", "Causes", 2),
        DocumentBlock("list", "- Moon\n- Sun"),
        DocumentBlock("code", "print(1)", language="python"),
    ]

    chunks = chunk_blocks(blocks)

    assert len(chunks) == 1
    assert chunks[0].heading == "Tides"
    assert "```python\nprint(1)\n```" in chunks[0].text


def test_the_heading_path_pops_when_a_sibling_heading_arrives() -> None:
    body = "\n\n".join(paragraph(30, f"{name} ") for name in ("one", "two", "three"))
    text = f"# Top\n\n## Left\n\n### Deep\n\n{paragraph(30, 'deep ')}\n\n## Right\n\n{body}"

    headings = {chunk.heading for chunk in chunk_markdown(text)}

    assert "Top > Left > Deep" in headings
    assert "Top > Right" in headings
    assert not any(heading is not None and "Left" in heading and "Right" in heading for heading in headings)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ChunkingConfig(target_tokens=0),
        lambda: ChunkingConfig(target_tokens=500, max_code_tokens=100),
        lambda: ChunkingConfig(overlap_ratio=1.0),
        lambda: ChunkingConfig(overlap_ratio=-0.1),
        lambda: ChunkingConfig(min_chunk_ratio=1.5),
    ],
)
def test_invalid_configurations_are_rejected(build: Callable[[], ChunkingConfig]) -> None:
    with pytest.raises(ValueError, match="chunk"):
        build()
