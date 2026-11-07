import sys
from collections.abc import Collection, Sequence
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import Settings
from motionile.core.resources import Resources
from motionile.engine.ai.rag import ContentFormat, ExtractedDocument, ExtractionLimits
from motionile.engine.ai.rag.sandboxed import ParseProcessConfig, extract_in_subprocess
from motionile.engine.safety import UNAVAILABLE_REASON, ImageSubject, SafetyVerdict, SubjectType, TextSubject
from motionile.engine.safety.decisions import INJECTION_REASON
from motionile.modules.knowledge.ports import ChunkScreening, ChunkToScreen, DocumentExtractor
from motionile.modules.safety import safety_service_for, screen_upload_or_raise

DOCUMENT_MEDIA_TYPE: Final = "application/octet-stream"


def parse_process_for(settings: Settings) -> ParseProcessConfig:
    process = settings.process_environment
    safety = settings.safety
    allowed = {"PATH": process.path, "SYSTEMROOT": process.system_root}
    return ParseProcessConfig(
        memory_mib=safety.parser_memory_mib,
        cpu_seconds=safety.parser_cpu_seconds,
        wall_seconds=float(safety.parser_wall_seconds),
        require_limits=sys.platform != "win32",
        environment={name: value for name, value in allowed.items() if value},
    )


def sandboxed_extractor(settings: Settings) -> DocumentExtractor:
    process = parse_process_for(settings)

    async def extract(data: bytes, limits: ExtractionLimits, allowed: Collection[ContentFormat]) -> ExtractedDocument:
        return await extract_in_subprocess(data, limits=limits, process=process, allowed=allowed)

    return extract


def only_injection(verdict: SafetyVerdict) -> bool:
    return verdict.blocked and verdict.reason_code == INJECTION_REASON


class SafetyKnowledgeScreening:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen_document(self, user_id: UUID, source_id: UUID, data: bytes) -> None:
        subject = ImageSubject(SubjectType.KNOWLEDGE_DOCUMENT, user_id, subject_id=source_id)
        await screen_upload_or_raise(self._resources, subject, data, DOCUMENT_MEDIA_TYPE, is_image=False)

    async def screen_chunks(
        self, user_id: UUID, job_id: UUID | None, *, web: bool, chunks: Sequence[ChunkToScreen]
    ) -> ChunkScreening:
        subject_type = SubjectType.WEB_RESULT if web else SubjectType.KNOWLEDGE_CHUNK
        subjects = [
            TextSubject(subject_type, chunk.text, user_id, job_id=job_id, subject_id=chunk.chunk_id) for chunk in chunks
        ]
        verdicts = await safety_service_for(None, self._resources).check_texts(subjects)
        unavailable = any(verdict.reason_code == UNAVAILABLE_REASON and not verdict.allowed for verdict in verdicts)
        paired = list(zip(chunks, verdicts, strict=True))
        flagged = frozenset(chunk.chunk_id for chunk, verdict in paired if only_injection(verdict))
        dropped = frozenset(
            chunk.chunk_id
            for chunk, verdict in paired
            if chunk.chunk_id not in flagged and (verdict.blocked or (web and verdict.held))
        )
        return ChunkScreening(dropped=dropped, unavailable=unavailable, flagged=flagged)

    async def excluded_chunks(self, session: AsyncSession, chunk_ids: Collection[UUID]) -> frozenset[UUID]:
        service = safety_service_for(session, self._resources)
        return await service.excluded_subjects(SubjectType.KNOWLEDGE_CHUNK, list(chunk_ids))
