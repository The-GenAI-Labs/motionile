from motionile.modules.publishing.providers import ProviderRegistry
from motionile.modules.publishing.schemas import CredentialFieldView, PlatformConnectionView


def connection_views(registry: ProviderRegistry) -> list[PlatformConnectionView]:
    views: list[PlatformConnectionView] = []
    for platform in sorted(registry.platforms(), key=lambda item: item.value):
        descriptor = registry.descriptor(platform)
        views.append(
            PlatformConnectionView(
                platform=platform,
                kind=descriptor.kind,
                content_kind=platform.content_kind,
                variants=list(descriptor.variants),
                selects_account=descriptor.selects_account,
                credential_fields=[
                    CredentialFieldView(
                        name=item.name,
                        label=item.label,
                        secret=item.secret,
                        required=item.required,
                        max_length=item.max_length,
                        help=item.help,
                        help_url=item.help_url,
                    )
                    for item in descriptor.credential_fields
                ],
            )
        )
    return views
