from motionile.core.resources import Resources
from motionile.modules.memory.ai_wiring import embedder_for, extractor_for
from motionile.modules.memory.embeddings import MemoryEmbeddings
from motionile.modules.memory.proposals import MemoryProposer
from motionile.modules.memory.repository import SqlMemoryRepository
from motionile.modules.memory.runtime import PlatformRuntimeSettings
from motionile.modules.memory.screening import SafetyMemoryScreen
from motionile.modules.memory.service import EnqueueEmbed, EnqueueFeedback, MemoryService
from motionile.modules.memory.sources import user_text_sources


def build_memory_service(
    resources: Resources, enqueue_embed: EnqueueEmbed, enqueue_feedback: EnqueueFeedback
) -> MemoryService:
    return MemoryService(
        transaction=resources.database.transaction,
        store_factory=SqlMemoryRepository,
        runtime=PlatformRuntimeSettings(resources.redis_store),
        embedder=embedder_for(resources),
        clock=resources.clock,
        enqueue_embed=enqueue_embed,
        enqueue_feedback=enqueue_feedback,
        screen=SafetyMemoryScreen(resources),
    )


def build_embeddings(resources: Resources) -> MemoryEmbeddings:
    return MemoryEmbeddings(resources.database.transaction, SqlMemoryRepository, embedder_for(resources))


def build_proposer(resources: Resources) -> MemoryProposer:
    return MemoryProposer(
        transaction=resources.database.transaction,
        store_factory=SqlMemoryRepository,
        runtime=PlatformRuntimeSettings(resources.redis_store),
        extractor=extractor_for(resources),
        embedder=embedder_for(resources),
        sources=user_text_sources,
        clock=resources.clock,
        screen=SafetyMemoryScreen(resources),
    )
