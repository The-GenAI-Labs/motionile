from typing import Annotated

from fastapi import Depends
from pydantic import SecretStr

from motionile.core.config import PublishingSettings
from motionile.core.dependencies import ResourcesDep
from motionile.core.resources import Resources
from motionile.modules.publishing.callbacks import CallbackSource, PlatformCallbackService
from motionile.modules.publishing.callbacks_repository import SqlCallbackRepository


def callback_secrets(settings: PublishingSettings, source: CallbackSource) -> list[SecretStr]:
    secret = settings.facebook_app_secret if source is CallbackSource.META else settings.threads_app_secret
    return [secret] if secret is not None else []


def callbacks_service_for(resources: Resources) -> PlatformCallbackService:
    settings = resources.settings
    return PlatformCallbackService(
        transaction=resources.database.transaction,
        store_factory=SqlCallbackRepository,
        secrets_for=lambda source: callback_secrets(settings.publishing, source),
        clock=resources.clock,
        web_origin=settings.auth.web_origin,
        publish_event=resources.events.publish_after_commit,
    )


def get_callbacks_service(resources: ResourcesDep) -> PlatformCallbackService:
    return callbacks_service_for(resources)


CallbacksServiceDep = Annotated[PlatformCallbackService, Depends(get_callbacks_service)]
