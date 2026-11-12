from typing import Any
from uuid import UUID

from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.brand.exceptions import BrandFontNotFoundError, BrandFontReservedNameError
from motionile.modules.brand.models import BrandFont
from motionile.modules.brand.repository import FontStoreFactory, ProfileStoreFactory, Transaction
from motionile.modules.brand.schemas import AdminBrandFontList, AdminBrandFontView, BrandFontUpdateRequest


def admin_view(font: BrandFont, profiles_using: int) -> AdminBrandFontView:
    return AdminBrandFontView.model_validate(
        {
            "key": font.key,
            "family": font.family,
            "category": font.category,
            "scripts": list(font.scripts),
            "weights": list(font.weights),
            "is_variable": font.is_variable,
            "license_name": font.license_name,
            "license_url": font.license_url,
            "upstream_url": font.upstream_url,
            "source_package": font.source_package,
            "source_version": font.source_version,
            "reserved_font_name": font.reserved_font_name,
            "is_enabled": font.is_enabled,
            "sort_order": font.sort_order,
            "profiles_using": profiles_using,
            "created_at": font.created_at,
            "updated_at": font.updated_at,
        }
    )


class BrandFontAdmin:
    def __init__(self, transaction: Transaction, fonts: FontStoreFactory, profiles: ProfileStoreFactory) -> None:
        self._transaction = transaction
        self._fonts = fonts
        self._profiles = profiles

    async def list_fonts(self) -> AdminBrandFontList:
        async with self._transaction() as session:
            fonts = await self._fonts(session).listed(enabled_only=False)
            profiles = self._profiles(session)
            return AdminBrandFontList(items=[admin_view(font, await profiles.using_font(font.key)) for font in fonts])

    async def get_font(self, key: str) -> AdminBrandFontView:
        async with self._transaction() as session:
            font = await self._fonts(session).get(key)
            if font is None:
                raise BrandFontNotFoundError
            return admin_view(font, await self._profiles(session).using_font(key))

    async def update_font(
        self, actor_id: UUID, key: str, request: BrandFontUpdateRequest, context: AuditContext | None = None
    ) -> AdminBrandFontView:
        values: dict[str, Any] = {name: getattr(request, name) for name in sorted(request.model_fields_set)}
        async with self._transaction() as session:
            store = self._fonts(session)
            current = await store.get(key)
            if current is None:
                raise BrandFontNotFoundError
            reserved = values.get("reserved_font_name", current.reserved_font_name)
            enabled = values.get("is_enabled", current.is_enabled)
            if reserved is not None and enabled:
                if "is_enabled" in values:
                    raise BrandFontReservedNameError(extensions={"reservedFontName": reserved})
                values["is_enabled"] = False
            updated = await store.update(key, values)
            if updated is None:
                raise BrandFontNotFoundError
            await record_audit(
                session,
                AuditEvent(
                    action="brand.font_updated",
                    actor_type=ActorType.ADMIN,
                    actor_user_id=actor_id,
                    target_type="brand_font",
                    target_id=key,
                    metadata={"fields": sorted(values), "enabled": updated.is_enabled},
                ),
                context,
            )
            return admin_view(updated, await self._profiles(session).using_font(key))
