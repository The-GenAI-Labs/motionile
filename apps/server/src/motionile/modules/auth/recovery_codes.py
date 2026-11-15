import secrets
from typing import Final

RECOVERY_ALPHABET: Final = "abcdefghjkmnpqrstuvwxyz23456789"
RECOVERY_CODE_COUNT: Final = 10
GROUP_LENGTHS: Final = (4, 4, 2)
CODE_LENGTH: Final = sum(GROUP_LENGTHS)
SEPARATORS: Final = ("-", " ")


def new_recovery_code() -> str:
    characters = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(CODE_LENGTH))
    return grouped(characters)


def new_recovery_codes() -> list[str]:
    return [new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]


def grouped(characters: str) -> str:
    groups: list[str] = []
    start = 0
    for length in GROUP_LENGTHS:
        groups.append(characters[start : start + length])
        start += length
    return "-".join(groups)


def normalize_recovery_code(value: str) -> str | None:
    characters = value.strip().lower()
    for separator in SEPARATORS:
        characters = characters.replace(separator, "")
    if len(characters) != CODE_LENGTH or any(character not in RECOVERY_ALPHABET for character in characters):
        return None
    return grouped(characters)
