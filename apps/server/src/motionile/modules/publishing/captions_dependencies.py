from typing import Annotated

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.modules.publishing.captions_factory import article_service_for, caption_service_for
from motionile.modules.publishing.captions_service import ArticleService, CaptionService


def get_caption_service(resources: ResourcesDep) -> CaptionService:
    return caption_service_for(resources)


def get_article_service(resources: ResourcesDep) -> ArticleService:
    return article_service_for(resources)


CaptionServiceDep = Annotated[CaptionService, Depends(get_caption_service)]
ArticleServiceDep = Annotated[ArticleService, Depends(get_article_service)]
