from collections.abc import Mapping, Sequence

from motionile.engine.ai.scenes.highlight import (
    FAMILY_NAMES,
    MAX_HIGHLIGHT_LINES,
    highlight_code,
    highlighted_payload,
)


def texts(line: Sequence[Mapping[str, object]]) -> str:
    return "".join(str(piece["t"]) for piece in line)


def test_python_is_split_into_lines_of_token_families() -> None:
    lines = highlight_code("def area(r):\n    return 3.14 * r  # circle\n", "python")

    assert [texts(line) for line in lines] == ["def area(r):", "    return 3.14 * r  # circle"]
    families = {str(piece["t"]).strip(): piece["c"] for line in lines for piece in line if str(piece["t"]).strip()}
    assert families["def"] == "keyword"
    assert families["area"] == "function"
    assert families["3.14"] == "number"
    assert families["# circle"] == "comment"


def test_every_family_is_a_known_class() -> None:
    sample = 'const name = "Ada"; // greet\nclass Box { constructor() { this.n = 1; } }'
    families = {str(piece["c"]) for line in highlight_code(sample, "ts") for piece in line}

    assert families <= FAMILY_NAMES


def test_unknown_languages_fall_back_to_plain_text() -> None:
    assert highlight_code("<b>x</b>\n\ny", "klingon") == [
        [{"t": "<b>x</b>", "c": "plain"}],
        [],
        [{"t": "y", "c": "plain"}],
    ]


def test_carriage_returns_are_normalized_and_the_text_is_kept_exactly() -> None:
    source = "a = 1\r\n\tb = '</script>'\r"

    lines = highlight_code(source, "python")

    assert [texts(line) for line in lines] == ["a = 1", "\tb = '</script>'"]


def test_line_count_is_bounded() -> None:
    lines = highlight_code("x\n" * (MAX_HIGHLIGHT_LINES + 50), "text")

    assert len(lines) == MAX_HIGHLIGHT_LINES


def test_payload_is_json_ready() -> None:
    assert highlighted_payload("x", "python") == [[{"t": "x", "c": "name"}]]
