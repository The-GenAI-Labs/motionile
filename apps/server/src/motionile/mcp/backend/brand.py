from uuid import UUID

from motionile.core.resources import Resources
from motionile.mcp.links import WebLinks
from motionile.mcp.models.brand import BrandColors, BrandProfileItem, BrandProfileList
from motionile.modules.brand import BrandService, brand_service_for


class BrandAdapter:
    def __init__(self, resources: Resources, links: WebLinks, service: BrandService | None = None) -> None:
        self._resources = resources
        self._links = links
        self._fixed_service = service

    @property
    def _service(self) -> BrandService:
        return self._fixed_service or brand_service_for(self._resources)

    async def profiles(self, user_id: UUID, cursor: str | None, limit: int) -> BrandProfileList:
        codec = self._resources.cursor_codec
        listing = await self._service.list_profiles(user_id, codec.decode(cursor) if cursor else None, limit)
        return BrandProfileList(
            profiles=[
                BrandProfileItem(
                    id=str(view.id),
                    name=view.name,
                    is_default=view.is_default,
                    niche=view.niche,
                    audience=view.audience,
                    tone=view.tone_preset,
                    language=view.language,
                    colors=BrandColors(
                        background=view.palette.background,
                        surface=view.palette.surface,
                        text=view.palette.text,
                        muted=view.palette.muted_text,
                        accent=view.palette.accent,
                        secondary=view.palette.secondary,
                    ),
                    heading_font=view.heading_font,
                    body_font=view.body_font,
                    has_logo=view.logo is not None,
                    intro=view.intro.enabled,
                    end_card=view.end_card.enabled,
                    watermark=view.watermark.enabled,
                    default_hashtags=list(view.default_hashtags),
                    pronunciations=len(view.pronunciations),
                    web_url=self._links.brand_profile(view.id),
                )
                for view in listing.items
            ],
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
            manage_url=self._links.brand,
        )
