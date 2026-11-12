from motionile.mcp.context import ToolContext
from motionile.mcp.models.account import (
    CreditBalance,
    DailyLimit,
    EstimateInput,
    EstimateResult,
    GetCreditsInput,
    ListVoicesInput,
    PublishQuoteRequest,
    Quote,
    VoiceList,
)
from motionile.mcp.registry import AnyTool, ToolSpec


async def list_voices(ctx: ToolContext, args: ListVoicesInput) -> VoiceList:
    return await ctx.runtime.backends.account.voices(ctx.user_id, args.language, args.kind, args.cursor, args.limit)


async def get_credits(ctx: ToolContext, _: GetCreditsInput) -> CreditBalance:
    wallet = await ctx.runtime.backends.account.wallet(ctx.user_id)
    remaining = await ctx.runtime.spend.remaining(ctx.principal)
    return CreditBalance(
        available=wallet.available,
        reserved=wallet.reserved,
        balance=wallet.balance,
        expiring_soon=wallet.expiring_soon,
        daily_limit=DailyLimit(limit=ctx.principal.daily_credit_limit, remaining=remaining),
        credits_url=ctx.runtime.links.credits,
    )


async def quote_for(ctx: ToolContext, args: EstimateInput) -> Quote:
    request = args.request
    if isinstance(request, PublishQuoteRequest):
        plan = await ctx.runtime.backends.publishing.plan(ctx.user_id, request.publication_id)
        wallet = await ctx.runtime.backends.account.wallet(ctx.user_id)
        return Quote(
            kind="publish",
            credits=plan.credits,
            available_credits=wallet.available,
            affordable=wallet.available >= plan.credits,
            breakdown={"targets": len(plan.targets), "valid": plan.valid},
        )
    return await ctx.runtime.backends.account.quote(ctx.user_id, request)


async def estimate(ctx: ToolContext, args: EstimateInput) -> EstimateResult:
    quote = await quote_for(ctx, args)
    remaining = await ctx.runtime.spend.remaining(ctx.principal)
    return EstimateResult(
        kind=quote.kind,
        credits=quote.credits,
        available_credits=quote.available_credits,
        affordable=quote.affordable,
        fits_daily_limit=remaining is None or quote.credits <= remaining,
        remaining_daily_credits=remaining,
        breakdown=quote.breakdown,
    )


def describe_estimate(out: EstimateResult) -> str:
    fits = "fits" if out.fits_daily_limit else "does not fit"
    return f"{out.kind} costs {out.credits} credits; {out.available_credits} available; {fits} today's limit."


def account_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_voices",
            title="List narration voices",
            description=(
                "Lists the narration voices the user can choose: built-in voices and the user's cloned voices, "
                "with preview links and which one is the default. Use it before setting voiceId on create_video "
                'or render_custom_video. Voice cloning stays in the web app. Free. Example: {"language": "en"}.'
            ),
            input_model=ListVoicesInput,
            output_model=VoiceList,
            handler=list_voices,
            summarize=lambda out: f"{len(out.voices)} voices.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_credits",
            title="Get credit balance",
            description=(
                "Returns the user's available, reserved and soon-expiring credits and how many more credits this "
                "connection may spend today. Use it when the user asks about credits or before an expensive "
                "request. Does not buy credits. Free. Example: get_credits with no arguments."
            ),
            input_model=GetCreditsInput,
            output_model=CreditBalance,
            handler=get_credits,
            summarize=lambda out: f"{out.available} credits available, {out.reserved} reserved.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="estimate",
            title="Estimate credits",
            description=(
                "Prices a request before it runs: create (Motionile AI video), custom (your own storyboard and "
                "scenes), revise or publish. Returns the credits, the available balance and whether it fits "
                "today's limit for this connection; for create the breakdown shows mediaCredits, the generated "
                "scene images reserved with media auto; for custom, pass the same scenes you will render so registry "
                "libraries and components are priced. Use it before any spending tool and tell the user the cost. "
                'Reserves nothing. Free. Example: {"request": {"kind": "publish", "publicationId": "<id>"}}.'
            ),
            input_model=EstimateInput,
            output_model=EstimateResult,
            handler=estimate,
            summarize=describe_estimate,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
