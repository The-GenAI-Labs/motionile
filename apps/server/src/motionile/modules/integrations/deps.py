from dataclasses import dataclass

from motionile.core.clock import Clock
from motionile.core.redis import RedisStore
from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.client_assertions import AssertionVerifier
from motionile.modules.integrations.client_metadata import DocumentFetcher
from motionile.modules.integrations.domain import IntegrationsConfig
from motionile.modules.integrations.ports import AuditRecorder, LimitsReader, StoreFactory, Transaction
from motionile.modules.integrations.tokens import McpAccessTokens


@dataclass(frozen=True, slots=True)
class IntegrationsDeps:
    transaction: Transaction
    store_factory: StoreFactory
    redis: RedisStore
    clock: Clock
    limits: LimitsReader
    tokens: McpAccessTokens
    config: IntegrationsConfig
    fetcher: DocumentFetcher
    audit: AuditRecorder
    cache: PrincipalCache
    assertions: AssertionVerifier
