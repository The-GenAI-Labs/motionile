from dataclasses import dataclass


@dataclass(frozen=True)
class PermissionDefinition:
    key: str
    description: str


PERMISSIONS = (
    PermissionDefinition("users.read", "Read users and their administrative details"),
    PermissionDefinition("users.manage", "Suspend, restore, and sign users out"),
    PermissionDefinition("users.roles.assign", "Assign roles to users"),
    PermissionDefinition("roles.read", "Read roles and permissions"),
    PermissionDefinition("roles.manage", "Create, edit, and delete roles"),
    PermissionDefinition("audit.read", "Read audit events"),
    PermissionDefinition("analytics.read", "Read administrative analytics"),
    PermissionDefinition("settings.read", "Read private system settings"),
    PermissionDefinition("settings.manage", "Update system settings"),
    PermissionDefinition("flags.manage", "Manage feature flags"),
    PermissionDefinition("catalog.manage", "Manage the catalog"),
    PermissionDefinition("billing.read", "Read products, orders, payments, subscriptions, refunds and webhook events"),
    PermissionDefinition("billing.products.manage", "Create, edit, version and activate products"),
    PermissionDefinition("billing.refunds.create", "Refund payments"),
    PermissionDefinition("billing.credits.adjust", "Grant or remove credits for a user"),
    PermissionDefinition("billing.webhooks.manage", "Replay and inspect webhook events"),
    PermissionDefinition("render.testbed", "Run renders through the admin test bed"),
    PermissionDefinition("voices.manage", "Curate the built-in voice catalog"),
    PermissionDefinition("music.manage", "Manage the licensed music library"),
    PermissionDefinition("prompts.manage", "Create, evaluate, activate and roll back prompt versions"),
    PermissionDefinition("skills.manage", "Curate system skills"),
    PermissionDefinition("jobs.read_all", "Read the generation jobs of every user"),
    PermissionDefinition("evals.run", "Start evaluation runs"),
    PermissionDefinition("publishing.read_all", "Read the publications and platform connections of every user"),
    PermissionDefinition("publishing.specs.manage", "Edit the platform specifications that limit publishing"),
    PermissionDefinition("moderation.manage", "Review content reports and disable shared videos, voices or accounts"),
    PermissionDefinition("support.read", "Read and resolve contact form messages"),
    PermissionDefinition("integrations.manage", "Review, verify and block MCP clients"),
    PermissionDefinition("safety.review", "Review held content and read safety statistics"),
    PermissionDefinition("safety.settings", "Change moderation thresholds, fail-closed switches and the classifier"),
    PermissionDefinition("brand.fonts.manage", "Curate the brand font library and its licence records"),
    PermissionDefinition("runtime.assets.manage", "Curate the runtime asset library and its licence records"),
    PermissionDefinition("media.usage.read", "Read scene media usage and its provider cost"),
)

PERMISSION_KEYS = frozenset(definition.key for definition in PERMISSIONS)
