from typing import Annotated, Final

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.resources import Resources
from motionile.modules.notifications.ses_webhook import (
    HttpSubscriptionConfirmer,
    RedisMessageLedger,
    SesWebhookService,
)
from motionile.modules.notifications.sns import CachedCertificateSource, SnsVerifier

SNS_CLIENT: Final = "sns"


def ses_webhook_service_for(resources: Resources) -> SesWebhookService:
    client = resources.provider_clients[SNS_CLIENT]
    return SesWebhookService(
        topic_arn=resources.settings.notifications.ses_notifications_topic_arn,
        verifier=SnsVerifier(CachedCertificateSource(client, resources.redis_store), resources.clock),
        ledger=RedisMessageLedger(resources.redis_store),
        confirmer=HttpSubscriptionConfirmer(client),
        transaction=resources.database.transaction,
    )


def get_ses_webhook_service(resources: ResourcesDep) -> SesWebhookService:
    return ses_webhook_service_for(resources)


SesWebhookServiceDep = Annotated[SesWebhookService, Depends(get_ses_webhook_service)]
