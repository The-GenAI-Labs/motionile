from motionile.engine.ai.guardrails.rules import run_input_rules
from motionile.engine.ai.memory import clean_content
from motionile.modules.memory.exceptions import MemoryContentRejectedError, MemoryContentTooLongError


def checked_content(content: str, max_length: int) -> str:
    cleaned = clean_content(content)
    if not cleaned:
        raise MemoryContentRejectedError(extensions={"reason": "empty"})
    if len(cleaned) > max_length:
        raise MemoryContentTooLongError(extensions={"maxLength": max_length})
    verdict = run_input_rules(cleaned, "instructions")
    if verdict is not None:
        raise MemoryContentRejectedError(extensions={"reason": verdict.code.value})
    return cleaned
