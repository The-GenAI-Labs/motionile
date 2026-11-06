from collections.abc import Mapping, Sequence
from uuid import UUID

from motionile.modules.media import Aspect
from motionile.modules.publishing.checkpoints import warning_codes
from motionile.modules.publishing.disclosure import disclosure_view
from motionile.modules.publishing.domain import (
    IN_FLIGHT_TARGET_STATUSES,
    AccountStatus,
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.models import ConnectedAccount, Publication, PublicationTarget
from motionile.modules.publishing.providers import ErrorClass
from motionile.modules.publishing.publication_schemas import (
    AccountSummaryView,
    PublicationItemView,
    PublicationSummaryView,
    PublicationView,
    TargetView,
)

STAGE_KEY = "stage"


def summary_of(targets: Sequence[PublicationTarget]) -> PublicationSummaryView:
    statuses = [TargetStatus(target.status) for target in targets]
    return PublicationSummaryView(
        total=len(targets),
        pending=statuses.count(TargetStatus.PENDING),
        in_flight=sum(1 for status in statuses if status in IN_FLIGHT_TARGET_STATUSES),
        published=statuses.count(TargetStatus.PUBLISHED),
        failed=statuses.count(TargetStatus.FAILED),
        unknown=statuses.count(TargetStatus.UNKNOWN),
        cancelled=statuses.count(TargetStatus.CANCELLED),
        credits_reserved=sum(target.credits_reserved for target in targets),
        credits_charged=sum(target.credits_charged for target in targets),
    )


def account_view(account: ConnectedAccount) -> AccountSummaryView:
    return AccountSummaryView(
        id=account.id,
        handle=account.handle,
        display_name=account.display_name,
        avatar_url=account.avatar_url,
        status=AccountStatus(account.status),
    )


def target_view(target: PublicationTarget, account: ConnectedAccount | None) -> TargetView:
    stage = target.state.get(STAGE_KEY)
    return TargetView(
        id=target.id,
        account_id=target.connected_account_id,
        account=account_view(account) if account is not None else None,
        platform=Platform(target.platform),
        aspect=Aspect(target.aspect),
        rendition_id=target.rendition_id,
        title=target.title,
        caption=target.caption,
        hashtags=list(target.hashtags),
        settings=dict(target.settings),
        article=dict(target.article) if target.article is not None else None,
        depends_on=list(target.depends_on),
        status=TargetStatus(target.status),
        external_post_id=target.external_post_id,
        external_url=target.external_url,
        attempts=target.attempts,
        last_error=target.last_error,
        last_error_code=target.last_error_code,
        error_class=ErrorClass(target.error_class) if target.error_class is not None else None,
        next_attempt_at=target.next_attempt_at,
        unknown_since=target.unknown_since,
        reconcile_attempts=target.reconcile_attempts,
        resolution=TargetResolution(target.resolution) if target.resolution is not None else None,
        published_at=target.published_at,
        credits_reserved=target.credits_reserved,
        credits_charged=target.credits_charged,
        stage=stage if isinstance(stage, str) else None,
        warnings=warning_codes(target.state),
        disclosure=disclosure_view(target),
    )


def publication_view(
    publication: Publication, targets: Sequence[PublicationTarget], accounts: Mapping[UUID, ConnectedAccount]
) -> PublicationView:
    return PublicationView(
        id=publication.id,
        job_id=publication.job_id,
        status=PublicationStatus(publication.status),
        master_caption=publication.master_caption,
        scheduled_at=publication.scheduled_at,
        timezone=publication.timezone,
        started_at=publication.started_at,
        completed_at=publication.completed_at,
        cancelled_at=publication.cancelled_at,
        created_at=publication.created_at,
        updated_at=publication.updated_at,
        summary=summary_of(targets),
        targets=[target_view(target, accounts.get(target.connected_account_id)) for target in targets],
    )


def item_view(publication: Publication, targets: Sequence[PublicationTarget]) -> PublicationItemView:
    return PublicationItemView(
        id=publication.id,
        job_id=publication.job_id,
        status=PublicationStatus(publication.status),
        scheduled_at=publication.scheduled_at,
        timezone=publication.timezone,
        created_at=publication.created_at,
        completed_at=publication.completed_at,
        platforms=[Platform(target.platform) for target in targets],
        summary=summary_of(targets),
    )
