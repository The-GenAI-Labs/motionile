from typing import Final

from motionile.core.resources import Resources
from motionile.modules.knowledge.factory import build_knowledge_service
from motionile.modules.knowledge.service import KnowledgeService
from motionile.modules.knowledge.tasks import defer_ingest

SERVICE_KEY: Final = "knowledge.service"


def knowledge_service_for(resources: Resources) -> KnowledgeService:
    return resources.shared_instance(SERVICE_KEY, lambda: build_knowledge_service(resources, defer_ingest))
