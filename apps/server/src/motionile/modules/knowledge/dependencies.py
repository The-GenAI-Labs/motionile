from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.knowledge.provider import knowledge_service_for
from motionile.modules.knowledge.service import KnowledgeService
from motionile.modules.knowledge.upload import DocumentUpload, read_document_upload


def get_knowledge_service(resources: ResourcesDep) -> KnowledgeService:
    return knowledge_service_for(resources)


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


KnowledgeServiceDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]


async def document_upload(request: Request, user_id: CurrentUserIdDep, service: KnowledgeServiceDep) -> DocumentUpload:
    del user_id
    return await read_document_upload(request, await service.upload_limit())


DocumentUploadDep = Annotated[DocumentUpload, Depends(document_upload)]
