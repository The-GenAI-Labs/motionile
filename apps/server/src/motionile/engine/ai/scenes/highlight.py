from collections.abc import Iterable
from typing import Final

from pydantic import JsonValue
from pygments import lex
from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name  # type: ignore[reportUnknownVariableType]
from pygments.token import Comment, Error, Keyword, Literal, Name, Number, Operator, Punctuation, String, Token
from pygments.token import _TokenType as TokenType  # type: ignore[reportPrivateUsage]

MAX_HIGHLIGHT_CHARS: Final = 8_000
MAX_HIGHLIGHT_LINES: Final = 200
PLAIN_FAMILY: Final = "plain"
LANGUAGE_LEXERS: Final[dict[str, str]] = {
    "bash": "bash",
    "c": "c",
    "cpp": "cpp",
    "csharp": "csharp",
    "css": "css",
    "go": "go",
    "html": "html",
    "java": "java",
    "javascript": "javascript",
    "js": "javascript",
    "json": "json",
    "kotlin": "kotlin",
    "php": "php",
    "python": "python",
    "py": "python",
    "ruby": "ruby",
    "rust": "rust",
    "shell": "bash",
    "sql": "sql",
    "swift": "swift",
    "ts": "typescript",
    "typescript": "typescript",
    "tsx": "tsx",
    "jsx": "javascript",
    "yaml": "yaml",
    "yml": "yaml",
    "text": "text",
}
TOKEN_FAMILIES: Final[tuple[tuple[TokenType, str], ...]] = (
    (Comment, "comment"),
    (String, "string"),
    (Number, "number"),
    (Keyword.Constant, "constant"),
    (Keyword.Type, "type"),
    (Keyword, "keyword"),
    (Name.Builtin, "builtin"),
    (Name.Function, "function"),
    (Name.Class, "type"),
    (Name.Decorator, "attribute"),
    (Name.Tag, "tag"),
    (Name.Attribute, "attribute"),
    (Name.Constant, "constant"),
    (Name.Variable, "variable"),
    (Name, "name"),
    (Literal, "string"),
    (Operator, "operator"),
    (Punctuation, "punctuation"),
    (Error, PLAIN_FAMILY),
    (Token, PLAIN_FAMILY),
)
FAMILY_NAMES: Final = frozenset(family for _, family in TOKEN_FAMILIES)

type HighlightedLine = list[dict[str, JsonValue]]


def lexer_for(language: str) -> Lexer:
    name = LANGUAGE_LEXERS.get(language.strip().lower(), "text")
    return get_lexer_by_name(name, stripnl=False, ensurenl=False, stripall=False, tabsize=0)


def family_of(token_type: TokenType) -> str:
    for parent, family in TOKEN_FAMILIES:
        if token_type in parent:
            return family
    return PLAIN_FAMILY


def append_piece(line: HighlightedLine, text: str, family: str) -> None:
    if not text:
        return
    if line and line[-1]["c"] == family:
        line[-1]["t"] = f"{line[-1]['t']}{text}"
        return
    line.append({"t": text, "c": family})


def split_lines(tokens: Iterable[tuple[TokenType, str]]) -> list[HighlightedLine]:
    lines: list[HighlightedLine] = [[]]
    for token_type, value in tokens:
        family = family_of(token_type)
        pieces = value.split("\n")
        for position, piece in enumerate(pieces):
            if position > 0:
                if len(lines) >= MAX_HIGHLIGHT_LINES:
                    return lines
                lines.append([])
            append_piece(lines[-1], piece, family)
    return lines


def highlight_code(code: str, language: str) -> list[HighlightedLine]:
    source = code.replace("\r\n", "\n").replace("\r", "\n")[:MAX_HIGHLIGHT_CHARS]
    if source.endswith("\n"):
        source = source[:-1]
    return split_lines(lex(source, lexer_for(language)))


def highlighted_payload(code: str, language: str) -> list[JsonValue]:
    return [list[JsonValue](line) for line in highlight_code(code, language)]
