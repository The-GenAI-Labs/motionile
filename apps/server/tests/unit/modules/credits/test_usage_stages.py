from uuid import uuid4

import pytest

from motionile.engine.ai.llm.embeddings import EMBED_STAGE as ENGINE_EMBED_STAGE
from motionile.engine.ai.memory.extractor import EXTRACT_STAGE, GUARD_STAGE
from motionile.engine.ai.references.knowledge import CONTEXT_STAGE as KNOWLEDGE_CONTEXT_STAGE
from motionile.engine.ai.references.web import CONTEXT_STAGE as WEB_CONTEXT_STAGE
from motionile.modules.credits.domain import UsageEntry
from motionile.modules.generation.context_repository import SEARCH_STAGE
from motionile.modules.knowledge.ingest import EMBED_STAGE as KNOWLEDGE_EMBED_STAGE
from motionile.modules.memory.embeddings import EMBED_STAGE as MEMORY_EMBED_STAGE
from motionile.modules.memory.proposals import PROPOSE_STAGE
from motionile.modules.memory.service import RECALL_STAGE
from motionile.modules.skills.scanner import SCAN_STAGE


@pytest.mark.parametrize(
    "stage",
    [
        ENGINE_EMBED_STAGE,
        EXTRACT_STAGE,
        GUARD_STAGE,
        KNOWLEDGE_CONTEXT_STAGE,
        WEB_CONTEXT_STAGE,
        SEARCH_STAGE,
        KNOWLEDGE_EMBED_STAGE,
        MEMORY_EMBED_STAGE,
        PROPOSE_STAGE,
        RECALL_STAGE,
        SCAN_STAGE,
    ],
)
def test_every_stage_the_context_features_record_is_a_valid_usage_stage(stage: str) -> None:
    entry = UsageEntry(user_id=uuid4(), stage=stage, provider="fake", key="usage:test")

    assert entry.stage == stage
