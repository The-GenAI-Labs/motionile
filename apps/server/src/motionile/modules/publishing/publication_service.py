import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import FieldError
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.audit import AuditContext
from motionile.modules.media import Aspect
from motionile.modules.publishing.checkpoints import CreditSplit
from motionile.modules.publishing.disclosure import DISCLOSURE_SETTING, apply_disclosure
from motionile.modules.publishing.domain import (
    AccountStatus,
    Platform,
    PublicationStatus,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import (
    PublicationNotEditableError,
    PublicationNotFoundError,
    PublicationScheduleInvalidError,
    PublicationTargetsInvalidError,
)
from motionile.modules.publishing.graph import PlannedTarget, dependencies_for
from motionile.modules.publishing.models import ConnectedAccount, PlatformSpec, Publication, PublicationTarget
from motionile.modules.publishing.ports import PublishableJob
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_schemas import (
    PublicationCreateRequest,
    PublicationEstimateView,
    PublicationItemView,
    PublicationUpdateRequest,
    PublicationView,
    TargetEstimateView,
    TargetInput,
    TargetValidationView,
    ValidationIssueView,
    ValidationView,
)
from motionile.modules.publishing.publication_support import (
    Gathered,
    PublicationDeps,
    announce,
    audit_publication,
    gather,
)
from motionile.modules.publishing.publication_views import item_view, publication_view
from motionile.modules.publishing.validation import (
    Issue,
    LiveLimits,
    TargetCheck,
    check_schedule,
    check_target,
    distinct_accounts,
)

logger = structlog.get_logger(__name__)

MAX_TITLE_FALLBACK: Final = 300
LIVE_LIMIT_CONCURRENCY: Final = 5


@dataclass(frozen=True, slots=True)
class PublicationListing:
    items: list[PublicationItemView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class TargetAmounts:
    platform: dict[UUID, int]
    rendition: dict[UUID, int]
    held_render: dict[UUID, int]
    needs_render: dict[UUID, bool]

    def total(self, target_id: UUID) -> int:
        return self.platform[target_id] + self.rendition[target_id]

    def held(self, target_id: UUID) -> int:
        return self.platform[target_id] + self.held_render[target_id]

    def split(self, target_id: UUID) -> CreditSplit:
        return CreditSplit(self.platform[target_id], self.held_render[target_id])


def resolve_schedule(value: datetime | None, timezone: str) -> datetime | None:
    if value is None:
        return None
    local = value if value.tzinfo is not None else value.replace(tzinfo=ZoneInfo(timezone))
    return local.astimezone(UTC)


def default_aspect(spec: PlatformSpec, job: PublishableJob) -> Aspect:
    wanted = {aspect.value for aspect in job.aspects}
    chosen = next((aspect for aspect in spec.aspects if aspect in wanted), spec.aspects[0])
    return Aspect(chosen)


def default_title(spec: PlatformSpec, job: PublishableJob) -> str | None:
    if spec.title_max_chars is None:
        return None
    return job.title[: min(spec.title_max_chars, MAX_TITLE_FALLBACK)]


def issue_view(issue: Issue) -> ValidationIssueView:
    return ValidationIssueView(code=issue.code, message=issue.message, field=issue.field, severity=issue.severity)


def disclosure_field(index: int) -> str:
    return f"targets.{index}.settings.{DISCLOSURE_SETTING}"


def build_target(  # noqa: PLR0913, PLR0917
    publication_id: UUID,
    spec: PlatformSpec,
    account: ConnectedAccount,
    item: TargetInput,
    job: PublishableJob,
    master_caption: str | None,
    index: int,
) -> PublicationTarget:
    target = PublicationTarget(
        id=new_id(),
        publication_id=publication_id,
        connected_account_id=account.id,
        platform=spec.platform,
        hashtags=[],
        settings={},
        depends_on=[],
        state={},
        status=TargetStatus.PENDING.value,
        attempts=0,
        reconcile_attempts=0,
        credits_reserved=0,
        credits_charged=0,
        aspect=default_aspect(spec, job).value,
        ai_disclosure_required=False,
        ai_disclosure_applied=False,
        ai_disclosure_method=None,
    )
    apply_item(target, item, spec, job, master_caption, index)
    return target


def apply_item(  # noqa: PLR0913, PLR0917
    target: PublicationTarget,
    item: TargetInput,
    spec: PlatformSpec,
    job: PublishableJob,
    master_caption: str | None,
    index: int,
) -> None:
    target.aspect = (item.aspect or default_aspect(spec, job)).value
    target.title = item.title if item.title is not None else default_title(spec, job)
    target.caption = item.caption if item.caption is not None else master_caption
    target.hashtags = list(item.hashtags)
    target.settings = dict(item.settings)
    target.article = dict(item.article) if item.article is not None else None
    target.rendition_id = None
    apply_disclosure(target, job.ai_disclosure, field=disclosure_field(index))


def link_dependencies(targets: list[PublicationTarget]) -> None:
    planned = [PlannedTarget(target.id, Platform(target.platform), target.settings) for target in targets]
    resolved = dependencies_for(planned)
    for target in targets:
        target.depends_on = resolved[target.id]


def require_schedule(scheduled_at: datetime | None, now: datetime, horizon: timedelta) -> None:
    for issue in check_schedule(scheduled_at, now, horizon):
        raise PublicationScheduleInvalidError(issue.message, code=issue.code)


class PublicationsService:
    def __init__(self, deps: PublicationDeps) -> None:
        self._deps = deps

    async def create(
        self, user_id: UUID, request: PublicationCreateRequest, context: AuditContext | None = None
    ) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            job = await self._deps.jobs.publishable(session, user_id, request.job_id)
            limits = await self._deps.runtime.limits(session)
            scheduled_at = resolve_schedule(request.scheduled_at, request.timezone)
            require_schedule(scheduled_at, self._deps.clock.now(), limits.max_schedule)
            accounts, specs = await self._resolve_inputs(store, user_id, request.targets)
            publication = Publication(
                id=new_id(),
                user_id=user_id,
                job_id=job.id,
                master_caption=request.master_caption,
                scheduled_at=scheduled_at,
                timezone=request.timezone,
                status=PublicationStatus.DRAFT.value,
            )
            targets = [
                build_target(
                    publication.id,
                    specs[accounts[item.account_id].platform],
                    accounts[item.account_id],
                    item,
                    job,
                    request.master_caption,
                    index,
                )
                for index, item in enumerate(request.targets)
            ]
            self._require_aspects(targets, specs)
            link_dependencies(targets)
            await store.add_publication(publication, targets)
            await audit_publication(
                self._deps,
                session,
                user_id,
                "publication.created",
                publication.id,
                {"jobId": str(job.id), "platforms": sorted({target.platform for target in targets})},
                context,
            )
            announce(self._deps, session, publication, "publication.created")
            return publication_view(publication, targets, accounts)

    async def get(self, user_id: UUID, publication_id: UUID) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._require(store, user_id, publication_id)
            targets = await store.targets_of(user_id, publication.id)
            accounts = await store.accounts_by_ids(user_id, {target.connected_account_id for target in targets})
            return publication_view(publication, targets, accounts)

    async def list_publications(
        self,
        user_id: UUID,
        cursor: Cursor | None,
        limit: int,
        *,
        status: PublicationStatus | None,
        job_id: UUID | None,
    ) -> PublicationListing:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            rows = await store.page_publications(user_id, cursor, limit, status=status, job_id=job_id)
            shown = rows[:limit]
            grouped = await store.targets_for(user_id, [row.id for row in shown])
            items = [item_view(row, grouped[row.id]) for row in shown]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return PublicationListing(items, next_cursor)

    async def update(
        self,
        user_id: UUID,
        publication_id: UUID,
        request: PublicationUpdateRequest,
        context: AuditContext | None = None,
    ) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._require(store, user_id, publication_id, lock=True)
            if publication.status != PublicationStatus.DRAFT.value:
                raise PublicationNotEditableError
            job = await self._deps.jobs.publishable(session, user_id, publication.job_id)
            limits = await self._deps.runtime.limits(session)
            fields = request.model_fields_set
            if "master_caption" in fields:
                publication.master_caption = request.master_caption
            if "timezone" in fields and request.timezone is not None:
                publication.timezone = request.timezone
            if "scheduled_at" in fields or "timezone" in fields:
                source = request.scheduled_at if "scheduled_at" in fields else publication.scheduled_at
                scheduled_at = resolve_schedule(source, publication.timezone)
                require_schedule(scheduled_at, self._deps.clock.now(), limits.max_schedule)
                publication.scheduled_at = scheduled_at
            await store.save_publication(publication)
            targets = await store.targets_of(user_id, publication.id)
            if request.targets is not None:
                targets = await self._replace_targets(store, user_id, publication, targets, request.targets, job)
            accounts = await store.accounts_by_ids(user_id, {target.connected_account_id for target in targets})
            await audit_publication(self._deps, session, user_id, "publication.updated", publication.id, {}, context)
            announce(self._deps, session, publication, "publication.updated")
            return publication_view(publication, targets, accounts)

    async def validate(self, user_id: UUID, publication_id: UUID) -> ValidationView:
        gathered = await self.gathered(user_id, publication_id)
        live = await self.live_limits(user_id, gathered)
        return self.report(gathered, live)

    async def estimate(self, user_id: UUID, publication_id: UUID) -> PublicationEstimateView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._require(store, user_id, publication_id)
            gathered = await gather(self._deps, session, store, user_id, publication)
            amounts = await self.amounts(session, gathered)
            available = await self._deps.credits.available(session, user_id)
        lines = [
            TargetEstimateView(
                target_id=target.id,
                platform=Platform(target.platform),
                aspect=Aspect(target.aspect),
                platform_credits=amounts.platform[target.id],
                rendition_credits=amounts.rendition[target.id],
                total_credits=amounts.total(target.id),
                held_credits=amounts.held(target.id),
                needs_render=amounts.needs_render[target.id],
            )
            for target in gathered.targets
        ]
        total = sum(line.total_credits for line in lines)
        held = sum(line.held_credits for line in lines)
        return PublicationEstimateView(
            total_credits=total,
            held_credits=held,
            available_credits=available,
            affordable=available >= held,
            targets=lines,
        )

    async def gathered(self, user_id: UUID, publication_id: UUID) -> Gathered:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._require(store, user_id, publication_id)
            return await gather(self._deps, session, store, user_id, publication)

    async def amounts(self, session: AsyncSession, gathered: Gathered) -> TargetAmounts:
        prices = await self._deps.runtime.credits_for(session, [Platform(t.platform) for t in gathered.targets])
        owners = gathered.render_owners()
        each = await self._deps.pricing.extra_aspect_credits(session, gathered.known_duration_ms()) if owners else 0
        platform: dict[UUID, int] = {}
        rendition: dict[UUID, int] = {}
        held_render: dict[UUID, int] = {}
        needs: dict[UUID, bool] = {}
        for target in gathered.targets:
            platform[target.id] = prices[Platform(target.platform)]
            needs[target.id] = gathered.file_for(target.aspect) is None and target.rendition_id is None
            rendition[target.id] = each if owners.get(target.aspect) == target.id else 0
            held_render[target.id] = each if needs[target.id] else 0
        return TargetAmounts(platform, rendition, held_render, needs)

    def report(self, gathered: Gathered, live: dict[UUID, LiveLimits]) -> ValidationView:
        checks: list[TargetCheck] = []
        for target in gathered.targets:
            spec = gathered.specs.get(target.platform)
            if spec is None:
                checks.append(
                    TargetCheck(
                        target.id,
                        Platform(target.platform),
                        [Issue("platform_not_enabled", "Publishing to this platform is not available yet.")],
                    )
                )
                continue
            checks.append(
                check_target(
                    target,
                    spec,
                    gathered.accounts.get(target.connected_account_id),
                    available=gathered.available.get(target.platform, False),
                    media=gathered.media_facts(target),
                    live=live.get(target.id, LiveLimits()),
                )
            )
        publication_issues = check_schedule(
            gathered.publication.scheduled_at, self._deps.clock.now(), gathered.limits.max_schedule
        )
        if not distinct_accounts(gathered.targets):
            publication_issues.append(Issue("duplicate_account", "Each account can be selected once.", "targets"))
        return ValidationView(
            valid=not publication_issues and all(check.valid for check in checks),
            issues=[issue_view(issue) for issue in publication_issues],
            targets=[
                TargetValidationView(
                    target_id=check.target_id,
                    platform=check.platform,
                    valid=check.valid,
                    issues=[issue_view(issue) for issue in check.issues],
                )
                for check in checks
            ],
        )

    async def live_limits(self, user_id: UUID, gathered: Gathered) -> dict[UUID, LiveLimits]:
        semaphore = asyncio.Semaphore(LIVE_LIMIT_CONCURRENCY)

        async def read(target: PublicationTarget) -> tuple[UUID, LiveLimits]:
            account = gathered.accounts.get(target.connected_account_id)
            if (
                account is None
                or account.status != AccountStatus.ACTIVE.value
                or not gathered.available.get(target.platform, False)
            ):
                return target.id, LiveLimits()
            async with semaphore:
                try:
                    loaded = await self._deps.accounts.runtime_context(user_id, account.id)
                    limits = await self._deps.accounts.provider_of(loaded).limits(loaded.context)
                except Exception:
                    logger.warning("publishing.live_limits_failed", platform=target.platform)
                    return target.id, LiveLimits(unavailable=True)
            return target.id, LiveLimits(limits)

        pairs = await asyncio.gather(*(read(target) for target in gathered.targets))
        return dict(pairs)

    async def _resolve_inputs(
        self, store: PublicationStore, user_id: UUID, items: list[TargetInput]
    ) -> tuple[dict[UUID, ConnectedAccount], dict[str, PlatformSpec]]:
        identifiers = [item.account_id for item in items]
        errors: list[FieldError] = []
        if len(set(identifiers)) != len(identifiers):
            errors.append(
                FieldError(field="targets", message="Each account can be selected once.", type="duplicate_account")
            )
        accounts = await store.accounts_by_ids(user_id, identifiers)
        specs: dict[str, PlatformSpec] = {}
        for index, item in enumerate(items):
            account = accounts.get(item.account_id)
            if account is None or account.status == AccountStatus.DISCONNECTED.value:
                errors.append(
                    FieldError(
                        field=f"targets.{index}.accountId", message="Account not found.", type="account_not_found"
                    )
                )
                continue
            if account.platform not in specs:
                spec = await store.get_spec(account.platform)
                if spec is None:
                    errors.append(
                        FieldError(
                            field=f"targets.{index}.accountId",
                            message="Publishing to this platform is not available yet.",
                            type="platform_not_enabled",
                        )
                    )
                    continue
                specs[account.platform] = spec
        if errors:
            raise PublicationTargetsInvalidError(errors=errors)
        return accounts, specs

    @staticmethod
    def _require_aspects(targets: list[PublicationTarget], specs: dict[str, PlatformSpec]) -> None:
        errors = [
            FieldError(
                field=f"targets.{index}.aspect",
                message=f"This platform accepts {', '.join(specs[target.platform].aspects)} videos.",
                type="aspect_unsupported",
            )
            for index, target in enumerate(targets)
            if target.aspect not in specs[target.platform].aspects
        ]
        if errors:
            raise PublicationTargetsInvalidError(errors=errors)

    async def _replace_targets(  # noqa: PLR0913, PLR0917
        self,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        current: list[PublicationTarget],
        items: list[TargetInput],
        job: PublishableJob,
    ) -> list[PublicationTarget]:
        accounts, specs = await self._resolve_inputs(store, user_id, items)
        by_account = {target.connected_account_id: target for target in current}
        wanted = {item.account_id for item in items}
        await store.remove_targets(publication.id, [t.id for t in current if t.connected_account_id not in wanted])
        final: list[PublicationTarget] = []
        added: list[PublicationTarget] = []
        for index, item in enumerate(items):
            account = accounts[item.account_id]
            existing = by_account.get(item.account_id)
            if existing is None:
                created = build_target(
                    publication.id, specs[account.platform], account, item, job, publication.master_caption, index
                )
                added.append(created)
                final.append(created)
                continue
            apply_item(existing, item, specs[account.platform], job, publication.master_caption, index)
            final.append(existing)
        self._require_aspects(final, specs)
        link_dependencies(final)
        if added:
            await store.add_targets(added)
        for target in final:
            if target not in added:
                await store.save_target(target)
        return final

    @staticmethod
    async def _require(
        store: PublicationStore, user_id: UUID, publication_id: UUID, *, lock: bool = False
    ) -> Publication:
        publication = await store.get_publication(user_id, publication_id, lock=lock)
        if publication is None:
            raise PublicationNotFoundError
        return publication
