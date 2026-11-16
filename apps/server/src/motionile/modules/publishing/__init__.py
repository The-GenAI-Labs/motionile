from motionile.modules.publishing.admin_router import publishing_admin_router
from motionile.modules.publishing.callbacks_router import callbacks_router as publishing_callbacks_router
from motionile.modules.publishing.captions_factory import article_service_for, caption_service_for
from motionile.modules.publishing.captions_material import JobRef
from motionile.modules.publishing.captions_router import captions_router as publishing_captions_router
from motionile.modules.publishing.captions_service import ArticleService, CaptionService
from motionile.modules.publishing.counting import count_text, exceeds
from motionile.modules.publishing.dependencies import AccountsServiceDep, SpecsServiceDep
from motionile.modules.publishing.domain import (
    API_KEY_PLATFORMS,
    ARTICLE_PLATFORMS,
    OAUTH_PLATFORMS,
    PUBLICATION_TRANSITIONS,
    TARGET_TRANSITIONS,
    AccountStatus,
    ConnectionKind,
    ContentKind,
    CountingMethod,
    InvalidTransitionError,
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
    can_move_publication,
    can_move_target,
    derive_publication_status,
    require_publication_transition,
    require_target_transition,
)
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.exceptions import (
    AccountLimitReachedError,
    AccountNotConnectedError,
    AccountNotFoundError,
    CredentialsUnreadableError,
    JobNotPublishableError,
    PlatformNotConfiguredError,
    PlatformNotEnabledError,
    PlatformSpecNotFoundError,
    PublicationInsufficientCreditsError,
    PublicationInvalidError,
    PublicationNotCancellableError,
    PublicationNotEditableError,
    PublicationNotFoundError,
    PublicationNotPublishableError,
    PublicationTargetNotFoundError,
    TargetNotResolvableError,
    TargetNotRetryableError,
)
from motionile.modules.publishing.factory import (
    accounts_service_for,
    fake_world_for,
    http_for,
    publishing_test_controls_for,
    spec_seeder_for,
    specs_service_for,
    vault_for,
)
from motionile.modules.publishing.fake_controls import (
    CreatedAccount,
    PublishingTestControls,
    SeededAccount,
    SpecOverrides,
)
from motionile.modules.publishing.hooks import register_hooks
from motionile.modules.publishing.models import (
    AccountCredential,
    ConnectedAccount,
    PlatformSpec,
    Publication,
    PublicationTarget,
)
from motionile.modules.publishing.monitor_router import publishing_monitor_router
from motionile.modules.publishing.platforms_router import publishing_platforms_router
from motionile.modules.publishing.providers import PostState, Stage
from motionile.modules.publishing.providers.fake_world import (
    CallRecord,
    FailureKind,
    FailureScript,
    FakeWorld,
    IdentityScript,
    LimitsScript,
    StatusScript,
)
from motionile.modules.publishing.publication_dependencies import (
    AdminPublishingDep,
    PublicationsServiceDep,
    PublishFlowDep,
)
from motionile.modules.publishing.publication_factory import publications_service_for, publish_flow_for
from motionile.modules.publishing.publication_router import publications_router
from motionile.modules.publishing.publication_schemas import PublicationCreateRequest, TargetInput
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.router import publishing_router
from motionile.modules.publishing.scopes import OAUTH_SCOPES, scopes_for
from motionile.modules.publishing.service import AccountsService
from motionile.modules.publishing.settlement import (
    PublicationSettlementHook,
    PublicationSettlementHooks,
    TargetSpendChange,
    publication_settlement_hooks,
)
from motionile.modules.publishing.spec_model import (
    PlatformSpecSeed,
    SpecMetadata,
    SpecSeedError,
    load_spec_directory,
)
from motionile.modules.publishing.spec_service import SeedReport, SpecSeeder, SpecsService
from motionile.modules.publishing.subscribers import register_subscribers
from motionile.modules.publishing.vault import CredentialVault, SealedCredentials

register_subscribers()
register_hooks()


__all__ = [
    "API_KEY_PLATFORMS",
    "ARTICLE_PLATFORMS",
    "OAUTH_PLATFORMS",
    "OAUTH_SCOPES",
    "PUBLICATION_TRANSITIONS",
    "TARGET_TRANSITIONS",
    "AccountCredential",
    "AccountLimitReachedError",
    "AccountNeedsReconnect",
    "AccountNotConnectedError",
    "AccountNotFoundError",
    "AccountStatus",
    "AccountsService",
    "AccountsServiceDep",
    "AdminPublishingDep",
    "ArticleService",
    "CallRecord",
    "CaptionService",
    "ConnectedAccount",
    "ConnectionKind",
    "ContentKind",
    "CountingMethod",
    "CreatedAccount",
    "CredentialVault",
    "CredentialsUnreadableError",
    "FailureKind",
    "FailureScript",
    "FakeWorld",
    "IdentityScript",
    "InvalidTransitionError",
    "JobNotPublishableError",
    "JobRef",
    "LimitsScript",
    "Platform",
    "PlatformNotConfiguredError",
    "PlatformNotEnabledError",
    "PlatformSpec",
    "PlatformSpecNotFoundError",
    "PlatformSpecSeed",
    "PostState",
    "Publication",
    "PublicationCreateRequest",
    "PublicationInsufficientCreditsError",
    "PublicationInvalidError",
    "PublicationNotCancellableError",
    "PublicationNotEditableError",
    "PublicationNotFoundError",
    "PublicationNotPublishableError",
    "PublicationSettlementHook",
    "PublicationSettlementHooks",
    "PublicationStatus",
    "PublicationTarget",
    "PublicationTargetNotFoundError",
    "PublicationsService",
    "PublicationsServiceDep",
    "PublishFlow",
    "PublishFlowDep",
    "PublishingTestControls",
    "SealedCredentials",
    "SeedReport",
    "SeededAccount",
    "SpecMetadata",
    "SpecOverrides",
    "SpecSeedError",
    "SpecSeeder",
    "SpecsService",
    "SpecsServiceDep",
    "Stage",
    "StatusScript",
    "TargetInput",
    "TargetNotResolvableError",
    "TargetNotRetryableError",
    "TargetResolution",
    "TargetSpendChange",
    "TargetStatus",
    "accounts_service_for",
    "article_service_for",
    "can_move_publication",
    "can_move_target",
    "caption_service_for",
    "count_text",
    "derive_publication_status",
    "exceeds",
    "fake_world_for",
    "http_for",
    "load_spec_directory",
    "publication_settlement_hooks",
    "publications_router",
    "publications_service_for",
    "publish_flow_for",
    "publishing_admin_router",
    "publishing_callbacks_router",
    "publishing_captions_router",
    "publishing_monitor_router",
    "publishing_platforms_router",
    "publishing_router",
    "publishing_test_controls_for",
    "require_publication_transition",
    "require_target_transition",
    "scopes_for",
    "spec_seeder_for",
    "specs_service_for",
    "vault_for",
]
