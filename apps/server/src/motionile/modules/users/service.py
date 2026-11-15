from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal, cast
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit, after_rollback
from motionile.core.errors import ConflictError, NotFoundError, UnauthorizedError, ValidationAppError
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.security.identifiers import Identifier, normalize_identifier
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.engine.safety import SubjectType
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.notifications import Notification, enqueue_notification, suppressed_addresses
from motionile.modules.platform import PlatformService
from motionile.modules.users.avatar import process_avatar, sniff_media_type
from motionile.modules.users.consents import consent_service_for
from motionile.modules.users.events import UserDeletionRequested, UserSuspended
from motionile.modules.users.exceptions import WelcomeEntryInvalidError
from motionile.modules.users.models import User, UserContact, UserPreference
from motionile.modules.users.preference_checks import preference_guards
from motionile.modules.users.repository import UsersRepository
from motionile.modules.users.schemas import (
    AvatarResponse,
    ContactChallengeResponse,
    OnboardingResponse,
    OnboardingUpdateRequest,
    ProfileNotice,
    UserContactResponse,
    UserPreferencesResponse,
    UserPreferencesUpdateRequest,
    UserProfileResponse,
    UserProfileUpdateRequest,
)
from motionile.modules.users.screening import UploadToScreen, content_screening
from motionile.modules.users.welcome import BANNER_GRANT_WINDOW, BannerGrant, banner_grant

if TYPE_CHECKING:
    from motionile.modules.auth import OtpService


OPTIONAL_PREFERENCES = frozenset({"memory_enabled", "web_search_default"})
REVOKED_FAMILY_TTL = timedelta(minutes=20)
AVATAR_MAX_BYTES_KEY = "uploads.avatar_max_bytes"
PREFERENCE_DEFAULTS: dict[str, bool | str] = {"memory_enabled": True, "web_search_default": "auto"}


@dataclass(frozen=True, slots=True)
class ScreenedAvatar:
    user_id: UUID
    source: bytes = field(repr=False)


async def screen_avatar(resources: Resources, user_id: UUID, source: bytes) -> ScreenedAvatar:
    await content_screening.screen_upload(
        resources,
        UploadToScreen(SubjectType.AVATAR, user_id, source, sniff_media_type(source), is_image=True),
    )
    return ScreenedAvatar(user_id, source)


def require_newer_banner_grant(requested: BannerGrant | None, stored: BannerGrant | None, oldest: datetime) -> None:
    if requested is None or requested.created_at < oldest:
        raise WelcomeEntryInvalidError
    if stored is not None and (requested.created_at, requested.id) <= (stored.created_at, stored.id):
        raise WelcomeEntryInvalidError


def onboarding_of(row: UserPreference | None) -> OnboardingResponse:
    if row is None:
        return OnboardingResponse(tour_started=False, tour_dismissed=False, welcome_dismissed_for=None)
    return OnboardingResponse(
        tour_started=row.tour_started_at is not None,
        tour_dismissed=row.tour_dismissed_at is not None,
        welcome_dismissed_for=row.welcome_dismissed_entry_id,
    )


@dataclass(frozen=True)
class PrimaryContacts:
    name: str | None
    email: str | None
    phone: str | None


class UsersService:
    def __init__(
        self,
        session: AsyncSession,
        resources: Resources | None = None,
        audit_context: AuditContext | None = None,
    ) -> None:
        self.session = session
        self.resources = resources
        self.audit_context = audit_context or AuditContext()
        self.repository = UsersRepository(session)

    async def get(self, user_id: UUID, *, lock: bool = False) -> User:
        user = await self.repository.get(user_id, lock=lock)
        if user is None:
            raise UnauthorizedError(code="unauthenticated")
        return user

    async def find_contact(self, identifier: Identifier, *, verified_only: bool = True) -> UserContact | None:
        return await self.repository.find_contact(identifier, verified_only=verified_only)

    async def create_pending(self, name: str, identifier: Identifier, now: datetime) -> User:
        return await self.repository.create(name, identifier, now)

    async def create_verified(self, name: str, identifier: Identifier, now: datetime) -> User:
        return await self.repository.create(name, identifier, now, verified=True)

    async def contacts(self, user_id: UUID) -> list[UserContact]:
        return await self.repository.contacts(user_id)

    async def primary_verified_email(self, user_id: UUID) -> str | None:
        return await self.repository.primary_verified_email(user_id)

    async def primary_verified_contacts(self, user_id: UUID) -> PrimaryContacts | None:
        found = await self.repository.primary_verified_contacts(user_id)
        return PrimaryContacts(*found) if found is not None else None

    async def activate(self, user_id: UUID, identifier: Identifier, now: datetime) -> User:
        user = await self.get(user_id, lock=True)
        existing = await self.find_contact(identifier)
        if existing is not None and existing.user_id != user_id:
            raise ConflictError(code="verification_conflict")
        if user.status not in {"pending_verification", "active"}:
            raise UnauthorizedError(code="invalid_challenge")
        contacts = await self.contacts(user_id)
        for contact in contacts:
            if contact.kind == identifier.kind and contact.value.casefold() == identifier.value.casefold():
                try:
                    await self.repository.activate(user, contact, now)
                except IntegrityError as error:
                    raise ConflictError(code="verification_conflict") from error
                return user
        raise UnauthorizedError(code="invalid_challenge")

    async def mark_login(self, user_id: UUID, now: datetime) -> None:
        user = await self.get(user_id)
        user.last_login_at = now

    def require_resources(self) -> Resources:
        if self.resources is None:
            raise RuntimeError("user resources are required")
        return self.resources

    async def profile(self, user_id: UUID) -> UserProfileResponse:
        resources = self.require_resources()
        user = await self.get(user_id)
        avatar_url = (
            await resources.storage.presigned_get_url(user.avatar_storage_key, expires_in=timedelta(minutes=15))
            if user.avatar_storage_key
            else None
        )
        contacts = await self.contacts(user.id)
        suppressed = await suppressed_addresses(
            self.session, [str(item.value) for item in contacts if item.kind == "email"]
        )
        consent_required = await consent_service_for(self.session, resources.redis_store, resources.clock).required(
            user.id
        )
        notices: list[ProfileNotice] = []
        if any(item.is_primary and str(item.value).casefold() in suppressed for item in contacts):
            notices.append("email_suppressed")
        if consent_required:
            notices.append("consent_required")
        return UserProfileResponse(
            id=user.id,
            name=user.name,
            status=user.status,
            locale=user.locale,
            avatar_url=avatar_url,
            contacts=[self._contact(item, suppressed) for item in contacts],
            created_at=user.created_at,
            consent_required=consent_required,
            notices=notices,
        )

    async def suspend(self, target_id: UUID, *, actor_user_id: UUID | None, reason: str | None = None) -> bool:
        resources = self.require_resources()
        user = await self.repository.get_any(target_id, lock=True)
        if user is None:
            raise NotFoundError(code="user_not_found")
        if user.status == "suspended":
            return False
        if user.status != "active":
            raise ConflictError(code="user_suspend_invalid_status")
        if (
            "super_admin" in await self.repository.roles(target_id)
            and await self.repository.active_role_count("super_admin") <= 1
        ):
            raise ConflictError(code="last_super_admin")
        from motionile.modules.auth import revoke_user_sessions, session_families  # noqa: PLC0415

        user.status = "suspended"
        families = await session_families(self.session, target_id)
        await revoke_user_sessions(self.session, target_id, resources.clock.now(), "user_suspended")
        for family_id in families:
            await resources.redis_store.set(
                resources.redis_store.keys.key("auth.revoked", family_id), "1", ttl=REVOKED_FAMILY_TTL
            )
        resources.events.publish_after_commit(self.session, UserSuspended(user_id=target_id))
        await record(
            self.session,
            AuditEvent(
                action="users.suspend",
                actor_type=ActorType.ADMIN,
                actor_user_id=actor_user_id,
                target_type="user",
                target_id=str(target_id),
                metadata={"reason": reason} if reason else {},
            ),
            self.audit_context,
        )
        return True

    async def update_profile(self, user_id: UUID, body: UserProfileUpdateRequest) -> UserProfileResponse:
        user = await self.get(user_id, lock=True)
        if body.name is not None:
            user.name = body.name
        if body.locale is not None:
            user.locale = body.locale
        await self.session.flush()
        await self._audit("users.profile.updated", user_id)
        return await self.profile(user_id)

    async def _avatar_max_bytes(self) -> int:
        resources = self.require_resources()
        configured = await PlatformService(self.session, resources.redis_store).setting_value(AVATAR_MAX_BYTES_KEY)
        if isinstance(configured, bool) or not isinstance(configured, int):
            raise RuntimeError("avatar limit must be an integer")
        return configured

    async def avatar_limit(self, user_id: UUID) -> int:
        await self.get(user_id)
        return await self._avatar_max_bytes()

    async def set_avatar(self, avatar: ScreenedAvatar) -> AvatarResponse:
        resources = self.require_resources()
        user = await self.get(avatar.user_id, lock=True)
        user_id = user.id
        encoded = await process_avatar(avatar.source, await self._avatar_max_bytes())
        key = f"avatars/{user.id}/{new_id()}.webp"

        async def chunks() -> AsyncIterable[bytes]:
            yield encoded

        await resources.storage.put(key, chunks(), content_type="image/webp")

        async def delete_new() -> None:
            await resources.storage.delete(key)

        after_rollback(self.session, delete_new)
        previous = user.avatar_storage_key
        user.avatar_storage_key = key
        await self.session.flush()
        if previous is not None:

            async def delete_previous() -> None:
                await resources.storage.delete(previous)

            after_commit(self.session, delete_previous)
        await self._audit("users.avatar.updated", user_id)
        return AvatarResponse(url=await resources.storage.presigned_get_url(key, expires_in=timedelta(minutes=15)))

    async def delete_avatar(self, user_id: UUID) -> None:
        resources = self.require_resources()
        user = await self.get(user_id, lock=True)
        if user.avatar_storage_key is not None:
            previous = user.avatar_storage_key
            user.avatar_storage_key = None
            await self.session.flush()

            async def delete_previous() -> None:
                await resources.storage.delete(previous)

            after_commit(self.session, delete_previous)
        await self._audit("users.avatar.deleted", user_id)

    async def require_recent_authentication(self, family_id: UUID | None) -> None:
        resources = self.require_resources()
        await RecentAuthentications(resources.redis_store, resources.clock).require_family(family_id)

    async def request_contact(
        self, user_id: UUID, raw_identifier: str, *, family_id: UUID | None
    ) -> ContactChallengeResponse:
        resources = self.require_resources()
        identifier = normalize_identifier(raw_identifier)
        user = await self.get(user_id)
        await self.require_recent_authentication(family_id)
        existing = await self.repository.find_contact(identifier, verified_only=False)
        if existing is not None and existing.user_id == user.id:
            raise ConflictError(code="contact_exists")
        ticket, _, code = await self._otp().issue("add_contact", identifier, user.id)
        enqueue_notification(
            resources,
            self.session,
            Notification(
                destination=identifier.value,
                channel="email" if identifier.kind == "email" else "whatsapp",
                template="contact_verification",
                code=code,
            ),
        )
        await self._audit("users.contact.requested", user.id)
        return ContactChallengeResponse(
            challenge_token=ticket,
            destination=self._masked(identifier),
            channel="email" if identifier.kind == "email" else "whatsapp",
        )

    async def verify_contact(self, user_id: UUID, ticket: str, code: str) -> UserContactResponse:
        resources = self.require_resources()
        challenge = await self._otp().verify(ticket, "add_contact", code)
        if challenge.user_id != user_id:
            raise UnauthorizedError(code="invalid_challenge")
        identifier = challenge.identifier
        await self.get(user_id, lock=True)
        existing = await self.repository.find_contact(identifier)
        if existing is not None and existing.user_id != user_id:
            raise ConflictError(code="verification_conflict")
        contacts = await self.contacts(user_id)
        contact = UserContact(
            id=new_id(),
            user_id=user_id,
            kind=identifier.kind,
            value=identifier.value,
            verified_at=resources.clock.now(),
            is_primary=not any(item.kind == identifier.kind and item.is_primary for item in contacts),
        )
        try:
            await self.repository.add_contact(contact)
        except IntegrityError as error:
            raise ConflictError(code="verification_conflict") from error
        await self._security_notice(user_id, contact.id)
        await self._audit("users.contact.verified", user_id, str(contact.id))
        return self._contact(contact)

    async def set_primary_contact(
        self, user_id: UUID, contact_id: UUID, *, family_id: UUID | None
    ) -> UserContactResponse:
        await self.get(user_id, lock=True)
        await self.require_recent_authentication(family_id)
        contact = await self.repository.contact(user_id, contact_id, lock=True)
        if contact is None:
            raise NotFoundError(code="contact_not_found")
        if contact.verified_at is None:
            raise ConflictError(code="contact_unverified")
        await self.repository.set_primary(user_id, contact)
        await self._security_notice(user_id, contact.id)
        await self._audit("users.contact.primary_changed", user_id, str(contact.id))
        return self._contact(contact)

    async def remove_contact(self, user_id: UUID, contact_id: UUID, *, family_id: UUID | None) -> None:
        await self.get(user_id, lock=True)
        await self.require_recent_authentication(family_id)
        contact = await self.repository.contact(user_id, contact_id, lock=True)
        if contact is None:
            raise NotFoundError(code="contact_not_found")
        if contact.verified_at is not None and await self.repository.verified_contact_count(user_id) <= 1:
            raise ConflictError(code="last_verified_contact")
        if contact.is_primary:
            replacement = next(
                (
                    item
                    for item in await self.contacts(user_id)
                    if item.id != contact.id and item.kind == contact.kind and item.verified_at is not None
                ),
                None,
            )
            if replacement is not None:
                await self.repository.set_primary(user_id, replacement)
        await self.repository.remove_contact(contact)
        await self._security_notice(user_id, contact.id)
        await self._audit("users.contact.removed", user_id, str(contact.id))

    async def preferences(self, user_id: UUID) -> UserPreferencesResponse:
        await self.get(user_id)
        row = await self.repository.preference(user_id)
        if row is None:
            return UserPreferencesResponse(
                default_style=None,
                pace="normal",
                language="en",
                depth="standard",
                default_voice_id=None,
                default_aspect="16:9",
                captions_enabled=True,
                memory_enabled=True,
                web_search_default="auto",
            )
        return UserPreferencesResponse.model_validate(row)

    async def update_preferences(self, user_id: UUID, body: UserPreferencesUpdateRequest) -> UserPreferencesResponse:
        resources = self.require_resources()
        await self.get(user_id)
        settings = PlatformService(self.session, resources.redis_store)
        checks = {
            "default_style": (body.default_style, "preferences.styles"),
            "pace": (body.pace, "preferences.paces"),
            "language": (body.language, "preferences.languages"),
            "depth": (body.depth, "preferences.depths"),
            "default_aspect": (body.default_aspect, "preferences.aspects"),
        }
        for value, key in checks.values():
            allowed = await settings.setting_value(key)
            if not isinstance(allowed, list) or (value is not None and value not in allowed):
                raise ValidationAppError(code="preference_value_invalid")
        if body.default_voice_id is not None:
            await preference_guards.check_default_voice(self.session, user_id, body.default_voice_id)
        row = await self.repository.preference(user_id)
        values = {
            key: value
            for key, value in body.model_dump(by_alias=False).items()
            if key not in OPTIONAL_PREFERENCES or value is not None
        }
        if row is None:
            row = UserPreference(user_id=user_id, **{**PREFERENCE_DEFAULTS, **values})
            self.session.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)
        await self.session.flush()
        await self._audit("users.preferences.updated", user_id)
        return UserPreferencesResponse.model_validate(row)

    async def onboarding(self, user_id: UUID) -> OnboardingResponse:
        await self.get(user_id)
        return onboarding_of(await self.repository.preference(user_id))

    async def update_onboarding(self, user_id: UUID, body: OnboardingUpdateRequest) -> OnboardingResponse:
        resources = self.require_resources()
        await self.get(user_id, lock=True)
        row = await self.repository.preference(user_id)
        dismissed = row.welcome_dismissed_entry_id if row is not None else None
        requested = body.welcome_dismissed_for
        replaces_banner = requested is not None and requested != dismissed
        if replaces_banner and requested is not None:
            stored = await banner_grant(resources, self.session, user_id, dismissed) if dismissed is not None else None
            require_newer_banner_grant(
                await banner_grant(resources, self.session, user_id, requested),
                stored,
                resources.clock.now() - BANNER_GRANT_WINDOW,
            )
        if row is None:
            row = UserPreference(
                user_id=user_id,
                tour_started_at=None,
                tour_dismissed_at=None,
                welcome_dismissed_entry_id=None,
                **PREFERENCE_DEFAULTS,
            )
            self.session.add(row)
        now = resources.clock.now()
        if body.tour_started and row.tour_started_at is None:
            row.tour_started_at = now
        if body.tour_dismissed and row.tour_dismissed_at is None:
            row.tour_dismissed_at = now
        if replaces_banner:
            row.welcome_dismissed_entry_id = requested
        await self.session.flush()
        return onboarding_of(row)

    async def request_deletion(self, user_id: UUID) -> ContactChallengeResponse:
        resources = self.require_resources()
        contacts = [item for item in await self.contacts(user_id) if item.verified_at is not None and item.is_primary]
        contact = next((item for item in contacts if item.kind == "email"), contacts[0] if contacts else None)
        if contact is None:
            raise ConflictError(code="verified_contact_required")
        identifier = Identifier(cast("Literal['email', 'phone']", contact.kind), str(contact.value))
        ticket, _, code = await self._otp().issue("delete_account", identifier, user_id)
        enqueue_notification(
            resources,
            self.session,
            Notification(
                destination=identifier.value,
                channel="email" if identifier.kind == "email" else "whatsapp",
                template="account_deletion",
                code=code,
            ),
        )
        await self._audit("users.deletion.requested", user_id)
        return ContactChallengeResponse(
            challenge_token=ticket,
            destination=self._masked(identifier),
            channel="email" if identifier.kind == "email" else "whatsapp",
        )

    async def confirm_deletion(self, user_id: UUID, ticket: str, code: str) -> None:
        resources = self.require_resources()
        challenge = await self._otp().verify(ticket, "delete_account", code)
        if challenge.user_id != user_id:
            raise UnauthorizedError(code="invalid_challenge")
        user = await self.get(user_id, lock=True)
        if (
            "super_admin" in await self.repository.roles(user_id)
            and await self.repository.active_role_count("super_admin") <= 1
        ):
            raise ConflictError(code="last_super_admin")
        now = resources.clock.now()
        from motionile.modules.auth import (  # noqa: PLC0415
            AuthRuntime,
            revoke_user_sessions,
            session_families,
        )

        families = await session_families(self.session, user_id)
        await revoke_user_sessions(self.session, user_id, now, "logout_all")

        for family_id in families:
            await AuthRuntime(resources).tokens.revoke(family_id)
        user.status = "deleted"
        user.deleted_at = now
        await self.session.flush()
        resources.events.publish_after_commit(self.session, UserDeletionRequested(user_id=user_id))
        await self._audit("users.deletion.confirmed", user_id)

    def _otp(self) -> OtpService:
        from motionile.modules.auth import AuthRuntime  # noqa: PLC0415

        return AuthRuntime(self.require_resources()).otp

    def _contact(self, contact: UserContact, suppressed: frozenset[str] = frozenset()) -> UserContactResponse:
        return UserContactResponse(
            id=contact.id,
            kind=cast("Literal['email', 'phone']", contact.kind),
            value=str(contact.value),
            verified=contact.verified_at is not None,
            primary=contact.is_primary,
            deliverable=str(contact.value).casefold() not in suppressed,
        )

    def _masked(self, identifier: Identifier) -> str:
        if identifier.kind == "email":
            local, domain = identifier.value.split("@", 1)
            return f"{local[:1]}***@{domain}"
        return f"***{identifier.value[-4:]}"

    async def _security_notice(self, user_id: UUID, changed_contact_id: UUID) -> None:
        resources = self.require_resources()
        for contact in await self.contacts(user_id):
            if contact.id != changed_contact_id and contact.verified_at is not None and contact.is_primary:
                enqueue_notification(
                    resources,
                    self.session,
                    Notification(
                        destination=str(contact.value),
                        channel="email" if contact.kind == "email" else "whatsapp",
                        template="contact_changed",
                    ),
                )

    async def _audit(self, action: str, user_id: UUID, target_id: str | None = None) -> None:
        await record(
            self.session,
            AuditEvent(
                action=action,
                actor_type=ActorType.USER,
                actor_user_id=user_id,
                target_type="user",
                target_id=target_id or str(user_id),
            ),
            self.audit_context,
        )
