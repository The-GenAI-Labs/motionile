from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.mcp.models.account import ExpiringCredits, Quote, VoiceItem, VoiceList, Wallet
from motionile.mcp.ports import GenerationQuote
from motionile.modules.credits import CreditsService
from motionile.modules.generation import generation_service_for
from motionile.modules.users import UsersService
from motionile.modules.voices import VoiceFilter, build_voices_service

READY_STATUS: Final = "ready"
QUOTE_SUMMARY_FIELDS: Final = frozenset({"kind", "credits", "availableCredits", "affordable"})


class AccountAdapter:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def voices(
        self, user_id: UUID, language: str | None, kind: str | None, cursor: str | None, limit: int
    ) -> VoiceList:
        resources = self._resources
        codec = resources.cursor_codec
        service = build_voices_service(resources)
        listing = await service.list_voices(
            user_id, VoiceFilter(language, kind, READY_STATUS), codec.decode(cursor) if cursor else None, limit
        )
        async with resources.database.transaction() as session:
            preferences = await UsersService(session).preferences(user_id)
        default = preferences.default_voice_id
        voices: list[VoiceItem] = []
        for voice in listing.items:
            preview = (await service.preview_url(user_id, voice.id)).url if voice.has_preview else None
            voices.append(
                VoiceItem(
                    id=str(voice.id),
                    name=voice.name,
                    kind=voice.kind.value,
                    language=voice.language,
                    tags=list(voice.tags),
                    is_default=voice.id == default,
                    preview_url=preview,
                )
            )
        return VoiceList(
            voices=voices,
            default_voice_id=str(default) if default is not None else None,
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
        )

    async def wallet(self, user_id: UUID) -> Wallet:
        resources = self._resources
        async with resources.database.transaction() as session:
            view = await CreditsService(resources.clock, resources.settings.billing).wallet(session, user_id)
        return Wallet(
            available=view.available,
            reserved=view.reserved,
            balance=view.balance,
            expiring_soon=[
                ExpiringCredits(credits=lot.remaining, expires_at=lot.expires_at.isoformat())
                for lot in view.expiring_soon
            ],
        )

    async def quote(self, user_id: UUID, request: GenerationQuote) -> Quote:
        resources = self._resources
        async with resources.database.transaction() as session:
            view = await generation_service_for(resources).quote(session, user_id, request)
        breakdown = {
            key: value
            for key, value in view.model_dump(mode="json", by_alias=True).items()
            if key not in QUOTE_SUMMARY_FIELDS
        }
        return Quote(
            kind=view.kind,
            credits=view.credits,
            available_credits=view.available_credits,
            affordable=view.affordable,
            breakdown=breakdown,
        )
