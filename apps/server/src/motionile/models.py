from motionile.core.db import Base
from motionile.core.idempotency import IdempotencyRecord
from motionile.modules.access import Permission, Role, RolePermission, UserRole
from motionile.modules.audit import AuditLogEntry
from motionile.modules.auth import Credential, MfaFactor, MfaRecoveryCode, OAuthIdentity, Session
from motionile.modules.billing import (
    BillingCustomer,
    Order,
    Payment,
    Product,
    ReconciliationRun,
    Refund,
    Subscription,
    WebhookEvent,
)
from motionile.modules.brand import BrandFont, BrandProfile
from motionile.modules.catalog import CatalogSlugHistory, Category, Topic
from motionile.modules.credits import CreditLedgerEntry, CreditLot, CreditReservation, CreditWallet, UsageRecord
from motionile.modules.generation import (
    Job,
    JobEvent,
    JobFeedback,
    JobMemory,
    JobSkill,
    JobSource,
    Scene,
    SceneMedia,
    ShareLink,
    Storyboard,
)
from motionile.modules.integrations import ApiKey, IntegrationUsage, McpClient, McpGrant, McpRefreshToken
from motionile.modules.knowledge import RagChunk, RagSource
from motionile.modules.media import Asset, MusicTrack, Render, Rendition, TtsCacheEntry
from motionile.modules.memory import Memory
from motionile.modules.moderation import ContentReport
from motionile.modules.notifications import EmailSuppression
from motionile.modules.platform import FeatureFlag, SystemSetting
from motionile.modules.prompts import EvalRun, PromptTemplate, PromptVersion
from motionile.modules.publishing import (
    AccountCredential,
    ConnectedAccount,
    PlatformSpec,
    Publication,
    PublicationTarget,
)
from motionile.modules.runtime_assets import RuntimeAsset
from motionile.modules.safety import ModerationEvent, SafetyReview
from motionile.modules.skills import Skill, SkillEmbedding, SkillFile, SkillVersion
from motionile.modules.studio import StudioAsset, StudioExport, StudioProject, StudioRevision
from motionile.modules.support import ContactMessage
from motionile.modules.users import User, UserConsent, UserContact, UserPreference
from motionile.modules.voices import Voice, VoiceConsent

metadata = Base.metadata

__all__ = [
    "AccountCredential",
    "ApiKey",
    "Asset",
    "AuditLogEntry",
    "BillingCustomer",
    "BrandFont",
    "BrandProfile",
    "CatalogSlugHistory",
    "Category",
    "ConnectedAccount",
    "ContactMessage",
    "ContentReport",
    "Credential",
    "CreditLedgerEntry",
    "CreditLot",
    "CreditReservation",
    "CreditWallet",
    "EmailSuppression",
    "EvalRun",
    "FeatureFlag",
    "IdempotencyRecord",
    "IntegrationUsage",
    "Job",
    "JobEvent",
    "JobFeedback",
    "JobMemory",
    "JobSkill",
    "JobSource",
    "McpClient",
    "McpGrant",
    "McpRefreshToken",
    "Memory",
    "MfaFactor",
    "MfaRecoveryCode",
    "ModerationEvent",
    "MusicTrack",
    "OAuthIdentity",
    "Order",
    "Payment",
    "Permission",
    "PlatformSpec",
    "Product",
    "PromptTemplate",
    "PromptVersion",
    "Publication",
    "PublicationTarget",
    "RagChunk",
    "RagSource",
    "ReconciliationRun",
    "Refund",
    "Render",
    "Rendition",
    "Role",
    "RolePermission",
    "RuntimeAsset",
    "SafetyReview",
    "Scene",
    "SceneMedia",
    "Session",
    "ShareLink",
    "Skill",
    "SkillEmbedding",
    "SkillFile",
    "SkillVersion",
    "Storyboard",
    "StudioAsset",
    "StudioExport",
    "StudioProject",
    "StudioRevision",
    "Subscription",
    "SystemSetting",
    "Topic",
    "TtsCacheEntry",
    "UsageRecord",
    "User",
    "UserConsent",
    "UserContact",
    "UserPreference",
    "UserRole",
    "Voice",
    "VoiceConsent",
    "WebhookEvent",
    "metadata",
]
