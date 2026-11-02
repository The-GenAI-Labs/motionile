from dataclasses import dataclass
from enum import Enum
from typing import Any, cast
from uuid import UUID

from pydantic import ValidationError

from motionile.core.errors import FieldError
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import ConnectionKind, ContentKind, CountingMethod, Platform
from motionile.modules.publishing.exceptions import (
    PlatformSpecInvalidError,
    PlatformSpecNotFoundError,
    PlatformSpecVersionConflictError,
)
from motionile.modules.publishing.models import PlatformSpec
from motionile.modules.publishing.repository import StoreFactory, Transaction
from motionile.modules.publishing.schemas import PlatformSpecList, PlatformSpecUpdateRequest, PlatformSpecView
from motionile.modules.publishing.service import AuditRecorder
from motionile.modules.publishing.spec_model import PlatformSpecSeed, SpecLimits

LIMIT_FIELDS = (
    "display_name",
    "aspects",
    "min_duration_ms",
    "max_duration_ms",
    "max_size_bytes",
    "caption_max_chars",
    "title_max_chars",
    "hashtag_max",
    "counting_method",
    "rate_limit_per_hour",
    "rate_limit_per_day",
    "account_limit_per_day",
    "required_settings",
    "api_version",
)


def spec_view(spec: PlatformSpec) -> PlatformSpecView:
    return PlatformSpecView(
        platform=Platform(spec.platform),
        display_name=spec.display_name,
        kind=ConnectionKind(spec.kind),
        content_kind=ContentKind(spec.content_kind),
        is_enabled=spec.is_enabled,
        aspects=[Aspect(value) for value in spec.aspects],
        min_duration_ms=spec.min_duration_ms,
        max_duration_ms=spec.max_duration_ms,
        max_size_bytes=spec.max_size_bytes,
        caption_max_chars=spec.caption_max_chars,
        title_max_chars=spec.title_max_chars,
        hashtag_max=spec.hashtag_max,
        counting_method=CountingMethod(spec.counting_method),
        rate_limit_per_hour=spec.rate_limit_per_hour,
        rate_limit_per_day=spec.rate_limit_per_day,
        account_limit_per_day=spec.account_limit_per_day,
        required_settings=list(spec.required_settings),
        api_version=spec.api_version,
        seed_revision=spec.seed_revision,
        version=spec.version,
        metadata=dict(spec.metadata_),
        created_at=spec.created_at,
        updated_at=spec.updated_at,
    )


def current_limits(spec: PlatformSpec) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(spec, name) for name in LIMIT_FIELDS}
    values["metadata"] = spec.metadata_
    return values


def audit_value(name: str, value: object) -> object:
    if name == "metadata":
        return "replaced"
    if isinstance(value, list):
        return [audit_value(name, item) for item in cast("list[object]", value)]
    return value.value if isinstance(value, Enum) else value


class SpecsService:
    def __init__(self, transaction: Transaction, store_factory: StoreFactory, audit: AuditRecorder = record) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._audit = audit

    async def list_specs(self) -> PlatformSpecList:
        async with self._transaction() as session:
            specs = await self._store_factory(session).list_specs()
        return PlatformSpecList(items=[spec_view(spec) for spec in specs])

    async def update_spec(
        self, platform: Platform, body: PlatformSpecUpdateRequest, actor_id: UUID, context: AuditContext | None = None
    ) -> PlatformSpecView:
        changes = {name: getattr(body, name) for name in body.model_fields_set if name != "version"}
        async with self._transaction() as session:
            store = self._store_factory(session)
            spec = await store.get_spec(platform.value, lock=True)
            if spec is None:
                raise PlatformSpecNotFoundError
            if spec.version != body.version:
                raise PlatformSpecVersionConflictError
            limit_changes = {name: value for name, value in changes.items() if name != "is_enabled"}
            validated = self._validated(spec, limit_changes)
            if "is_enabled" in changes:
                spec.is_enabled = bool(changes["is_enabled"])
            if limit_changes:
                for name, value in validated.column_values().items():
                    setattr(spec, name, value)
            spec.version += 1
            await store.save_spec(spec)
            await self._audit(
                session,
                AuditEvent(
                    action="publishing.spec_updated",
                    actor_type=ActorType.ADMIN,
                    actor_user_id=actor_id,
                    target_type="platform_spec",
                    target_id=platform.value,
                    metadata={
                        "version": spec.version,
                        "changes": {name: audit_value(name, value) for name, value in changes.items()},
                    },
                ),
                context,
            )
            return spec_view(spec)

    @staticmethod
    def _validated(spec: PlatformSpec, changes: dict[str, Any]) -> SpecLimits:
        candidate = {**current_limits(spec), **changes}
        try:
            return SpecLimits.model_validate(candidate)
        except ValidationError as error:
            raise PlatformSpecInvalidError(
                errors=[
                    FieldError(
                        field=".".join(str(part) for part in item["loc"]),
                        message=item["msg"],
                        type=item["type"],
                    )
                    for item in error.errors(include_url=False)
                ]
            ) from None


@dataclass(frozen=True, slots=True)
class SeedReport:
    created: int
    updated: int
    unchanged: int
    skipped_edited: int
    flags_created: int


class SpecSeeder:
    def __init__(self, transaction: Transaction, store_factory: StoreFactory) -> None:
        self._transaction = transaction
        self._store_factory = store_factory

    async def sync(self, seeds: list[PlatformSpecSeed]) -> SeedReport:
        created = updated = unchanged = skipped = flags = 0
        async with self._transaction() as session:
            store = self._store_factory(session)
            for seed in seeds:
                spec = await store.get_spec(seed.platform.value, lock=True)
                if spec is None:
                    await store.insert_spec(seed.insert_values())
                    created += 1
                elif spec.seed_revision >= seed.revision:
                    unchanged += 1
                elif spec.version > 1:
                    skipped += 1
                else:
                    for name, value in seed.insert_values().items():
                        if name not in {"platform", "is_enabled", "version"}:
                            setattr(spec, name, value)
                    await store.save_spec(spec)
                    updated += 1
                description = f"Allow connecting and publishing to {seed.display_name}"
                flags += await store.ensure_flag(seed.platform.flag_key, description)
        return SeedReport(created, updated, unchanged, skipped, flags)
