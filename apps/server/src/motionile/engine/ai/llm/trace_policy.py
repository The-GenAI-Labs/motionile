import re
from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import ImageBlock, LlmCall, UserBlock
from motionile.engine.ai.llm.redaction import trace_text

PRIVATE_TAGS: Final = frozenset(
    {
        "user_memory",
        "reference_document",
        "user_skill",
        "feedback_comment",
        "storyboard_edit",
        "revision_instructions",
    }
)
SAFE_ATTRIBUTES: Final = frozenset({"id", "name", "flagged"})
WITHHELD_STAGES: Final = frozenset({"memory_extract", "memory_guard", "skills_scan"})
WITHHELD_VALUE: Final = "withheld"
BLOCK_HEAD: Final = re.compile(r'\A<(?P<tag>[a-z_]+)(?P<attributes>(?: [a-z_]+="[^"]*")*)>\n')
ATTRIBUTE: Final = re.compile(r'(?P<name>[a-z_]+)="(?P<value>[^"]*)"')


def is_withheld(call: LlmCall) -> bool:
    return call.context.stage in WITHHELD_STAGES or call.metadata.get(CallMetadataKey.TRACE.value) == WITHHELD_VALUE


def block_summary(block: UserBlock) -> str:
    if isinstance(block, ImageBlock):
        return f"[image: {block.label}]"
    head = BLOCK_HEAD.match(block)
    if head is None or head["tag"] not in PRIVATE_TAGS:
        return block
    tag = head["tag"]
    attributes = "".join(
        f' {item["name"]}="{item["value"]}"'
        for item in ATTRIBUTE.finditer(head["attributes"])
        if item["name"] in SAFE_ATTRIBUTES
    )
    tail = re.search(rf'\n</{re.escape(tag)}(?: [a-z_]+="[^"]*")?>\Z', block)
    closing = len(tail.group()) if tail is not None else 0
    length = max(len(block) - len(head.group()) - closing, 0)
    return f"<{tag}{attributes}>[{length} characters withheld]</{tag}>"


def blocks_length(blocks: Sequence[UserBlock]) -> int:
    return sum(len(block) for block in blocks if isinstance(block, str))


def trace_input(call: LlmCall) -> str:
    if is_withheld(call):
        return f"[{len(call.user_blocks)} blocks, {blocks_length(call.user_blocks)} characters withheld]"
    return trace_text("\n".join(block_summary(block) for block in call.user_blocks))


def trace_output(call: LlmCall, output_json: str) -> str:
    if is_withheld(call):
        return f"[{len(output_json)} characters withheld]"
    return trace_text(output_json)
