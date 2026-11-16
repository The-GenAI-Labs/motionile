from typing import Final

from motionile.mcp.confirmations import Declined, confirm
from motionile.mcp.context import NeedsInput, ToolContext
from motionile.mcp.errors import ToolFailed, ToolFailure
from motionile.mcp.links import publication_uri
from motionile.mcp.models.publishing import (
    AccountList,
    DraftPublicationInput,
    GetPublicationInput,
    ListAccountsInput,
    PublicationDraft,
    PublicationStatusView,
    PublishInput,
    PublishPlan,
    PublishResult,
)
from motionile.mcp.registry import READ_POLICY, SUBMIT_POLICY, AnyTool, LinkSpec, ToolSpec
from motionile.mcp.spending import guard_spend, replayed, reservation_hook, run_once
from motionile.mcp.ui.resources import PUBLISH_PREVIEW_URI

PUBLISHING_WRITE_POLICY: Final = "publishing.write"
PUBLISHING_PUBLISH_POLICY: Final = "publishing.publish"
MAX_PLAN_CAPTION_CHARS: Final = 280


async def list_connected_accounts(ctx: ToolContext, args: ListAccountsInput) -> AccountList:
    return await ctx.runtime.backends.publishing.accounts(ctx.user_id, args.cursor, args.limit)


async def draft_publication(ctx: ToolContext, args: DraftPublicationInput) -> PublicationDraft:
    return await ctx.runtime.backends.publishing.draft(ctx.principal, args)


async def get_publication(ctx: ToolContext, args: GetPublicationInput) -> PublicationStatusView:
    return await ctx.runtime.backends.publishing.get(ctx.user_id, args.publication_id)


def publish_message(plan: PublishPlan) -> str:
    when = f"at {plan.scheduled_at} ({plan.timezone})" if plan.scheduled_at else "now"
    lines = [f"Publish {when} to {len(plan.targets)} accounts for {plan.credits} credits:"]
    for target in plan.targets:
        text = target.caption or target.title or "(no caption)"
        if len(text) > MAX_PLAN_CAPTION_CHARS:
            text = f"{text[:MAX_PLAN_CAPTION_CHARS]}..."
        label = " [labelled as made with AI]" if target.ai_label else ""
        lines.append(f"- {target.platform} ({target.account}){label}: {text}")
    return "\n".join(lines)


def declined_result(ctx: ToolContext, plan: PublishPlan, decision: Declined) -> PublishResult:
    return PublishResult(
        publication_id=plan.publication_id,
        outcome=decision.action,
        status=plan.status,
        scheduled_at=plan.scheduled_at,
        credits_reserved=0,
        poll_after_seconds=None,
        web_url=ctx.runtime.links.publication(plan.publication_id),
        resource_uri=publication_uri(plan.publication_id),
    )


async def publish(ctx: ToolContext, args: PublishInput) -> PublishResult | NeedsInput:
    previous = await replayed(ctx, args.idempotency_key, PublishResult)
    if previous is not None:
        return previous
    publishing = ctx.runtime.backends.publishing
    plan = await publishing.plan(ctx.user_id, args.publication_id)
    if plan.status != "draft":
        raise ToolFailed(
            ToolFailure(code="refused", message="Only a draft can be published.", reason="publication_not_publishable")
        )
    if not plan.valid:
        raise ToolFailed(
            ToolFailure(
                code="validation_failed",
                message="Some targets break their platform rules. Fix them in the composer, then publish.",
                next_step=ctx.runtime.links.publication(plan.publication_id),
                reason="publication_invalid",
            )
        )
    await guard_spend(ctx, estimate=plan.credits, max_credits=args.max_credits)
    decision = await confirm(ctx, title="Publish a video", message=publish_message(plan))
    if isinstance(decision, NeedsInput):
        return decision
    if isinstance(decision, Declined):
        return declined_result(ctx, plan, decision)
    hook = reservation_hook(ctx, reference_type="publication")
    return await run_once(
        ctx,
        args.idempotency_key,
        PublishResult,
        lambda: publishing.publish(ctx.principal, args.publication_id, max_credits=args.max_credits, on_reserved=hook),
    )


def publication_links(uri: str, web_url: str) -> list[LinkSpec]:
    return [
        LinkSpec(uri=uri, name="Publication status", mime_type="application/json"),
        LinkSpec(uri=web_url, name="Open in Motionile", mime_type="text/html"),
    ]


def describe_status(out: PublicationStatusView) -> str:
    published = [target for target in out.targets if target.post_url]
    links = "; ".join(f"{target.platform}: {target.post_url}" for target in published)
    return f"Publication {out.status}. {links}".strip()


def publishing_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_connected_accounts",
            title="List connected accounts",
            description=(
                "Lists the social and blog accounts the user connected in Motionile, with their status. Use it to "
                "choose accountIds for draft_publication. Connecting a new account happens in the web app. Free. "
                "Example: list_connected_accounts with no arguments."
            ),
            input_model=ListAccountsInput,
            output_model=AccountList,
            handler=list_connected_accounts,
            summarize=lambda out: f"{len(out.accounts)} connected accounts.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="draft_publication",
            title="Draft a publication",
            description=(
                "Creates a draft post of a completed video for the chosen accounts, writes platform captions and, "
                "for blog accounts (DEV, Hashnode, WordPress, Ghost, Blogger), a full article with the video "
                "embedded, checks every target against its platform's limits and returns the credit estimate and a "
                "link to "
                "review it. Each target shows its AI label (disclosure): Motionile applies the label a platform "
                "requires for the video and refuses aiDisclosure false there; elsewhere aiDisclosure turns the "
                "optional label on or off. Never posts anything; use publish after the user reviews the draft. "
                "Free; publishing it later costs credits per target. "
                'Example: {"videoId": "<id>", "accountIds": ["<id>"], "tone": "friendly"}.'
            ),
            input_model=DraftPublicationInput,
            output_model=PublicationDraft,
            handler=draft_publication,
            summarize=lambda out: (
                f"Draft with {len(out.targets)} targets, {out.estimate.total_credits} credits to publish. "
                f"Review: {out.composer_url}"
            ),
            links=lambda out: [LinkSpec(uri=out.composer_url, name="Review the draft", mime_type="text/html")],
            audit_target=lambda args: ("job", str(args.video_id)),
            rate_policies=(READ_POLICY, PUBLISHING_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=False,
            ui_resource=PUBLISH_PREVIEW_URI,
        ),
        ToolSpec(
            name="publish",
            title="Publish a draft",
            description=(
                "Posts or schedules a reviewed draft to its accounts and spends credits per target. Only call it "
                "after the user asked to publish. The user confirms the targets, captions, AI labels, schedule "
                "and credits first; nothing is posted before that. Requires maxCredits (refused above it) and "
                "idempotencyKey "
                "(a repeat returns the first result). Returns at once; poll get_publication. "
                'Example: {"publicationId": "<id>", "maxCredits": 20, "idempotencyKey": "publish-123"}.'
            ),
            input_model=PublishInput,
            output_model=PublishResult,
            handler=publish,
            summarize=lambda out: f"Publication {out.outcome}. Track it: {out.web_url}",
            links=lambda out: publication_links(out.resource_uri, out.web_url),
            audit_target=lambda args: ("publication", str(args.publication_id)),
            rate_policies=(READ_POLICY, SUBMIT_POLICY, PUBLISHING_PUBLISH_POLICY),
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=True,
            confirmable=True,
        ),
        ToolSpec(
            name="get_publication",
            title="Get a publication",
            description=(
                "Returns a publication's status per target with links to the live posts. Poll it after publish "
                'every pollAfterSeconds until terminal is true. Free. Example: {"publicationId": "<id>"}.'
            ),
            input_model=GetPublicationInput,
            output_model=PublicationStatusView,
            handler=get_publication,
            summarize=describe_status,
            links=lambda out: publication_links(out.resource_uri, out.web_url),
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
