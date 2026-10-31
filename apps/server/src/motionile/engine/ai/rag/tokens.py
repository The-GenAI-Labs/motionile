from typing import Final

ASCII_TOKEN_WEIGHT: Final = 3
OTHER_TOKEN_WEIGHT: Final = 8
WEIGHT_DENOMINATOR: Final = 12


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    ascii_count = len(text.encode("ascii", "ignore"))
    other_count = len(text) - ascii_count
    weighted = ascii_count * ASCII_TOKEN_WEIGHT + other_count * OTHER_TOKEN_WEIGHT
    return max(1, -(-weighted // WEIGHT_DENOMINATOR))
