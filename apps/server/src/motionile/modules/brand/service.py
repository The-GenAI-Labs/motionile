import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

import structlog
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.storage.base import Storage
from motionile.engine.brand import (
    TONE_PRESETS,
    BrandCopyRules,
    BrandPalette,
    BrandTokens,
    CaptionStyle,
    EndCard,
    IntroSpec,
    LogoRef,
    Pronunciation,
    TonePreset,
    Watermark,
)
from motionile.engine.brand.contrast import ContrastReport, check_brand
from motionile.engine.brand.palette import PaletteSourceError, PaletteSuggestion, suggest_palette
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.engine.safety import ImageSubject, SubjectType, TextSubject
from motionile.modules.brand.exceptions import (
    BrandFontUnavailableError,
    BrandListTooLongError,
    BrandLogoRequiredError,
    BrandProfileLimitError,
    BrandProfileNameTakenError,
    BrandProfileNotFoundError,
    LogoInvalidError,
    PaletteContrastLowError,
    PronunciationDuplicateError,
)
from motionile.modules.brand.font_catalog import FALLBACK_FAMILY
from motionile.modules.brand.logo import (
    PNG_MEDIA_TYPE,
    LogoFormat,
    ProcessedLogo,
    StoredLogo,
    StoredLogoVariant,
    media_type_of,
    process_logo,
    sniff_format,
    stored_logo_of,
)
from motionile.modules.brand.models import BrandFont, BrandProfile
from motionile.modules.brand.preview_state import PreviewStateEraser
from motionile.modules.brand.pronunciation_sync import (
    DictionaryTarget,
    entries_of,
    pending_state,
    plan_for,
    sync_state_of,
)
from motionile.modules.brand.repository import (
    BrandProfileStore,
    FontStoreFactory,
    NewBrandProfile,
    ProfileStoreFactory,
    Transaction,
)
from motionile.modules.brand.runtime import BrandLimits, BrandRuntime
from motionile.modules.brand.safety import SafetyFactory, require_allowed
from motionile.modules.brand.schemas import (
    BrandFontList,
    BrandFontView,
    BrandProfileCreateRequest,
    BrandProfileUpdateRequest,
    BrandProfileView,
    ContrastCheckView,
    ContrastReportView,
    LogoView,
    PaletteCheckRequest,
    PaletteSuggestionView,
    PronunciationSyncView,
    SwatchView,
)
from motionile.modules.media import (
    AssetKind,
    AssetService,
    AssetSpec,
    brand_logo_key,
    brand_preview_prefix,
    brand_profile_prefix,
)
from motionile.modules.safety import ImageUploadsUnavailableError

logger = structlog.get_logger(__name__)

TEXT_FIELDS: Final = ("name", "niche", "audience", "tone_notes")
FONT_FIELDS: Final = ("heading_font", "body_font")
JSON_FIELDS: Final = ("palette", "intro", "watermark", "caption_style", "end_card")
LIST_SEPARATOR: Final = "\n"
SVG_EXTENSION: Final = "svg"
PNG_EXTENSION: Final = "png"

type EnqueueSync = Callable[[AsyncSession, UUID, UUID], None]
type EnqueueArchive = Callable[[AsyncSession, str], None]


@dataclass(frozen=True, slots=True)
class BrandProfileListing:
    items: list[BrandProfileView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class ResolvedBrand:
    profile_id: UUID
    tokens: BrandTokens
    copy_rules: BrandCopyRules
    pronunciation: PronunciationPlan
    logo_asset_ids: tuple[UUID, ...]
    caption_family: str
    font_scripts: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class BrandServiceDeps:
    transaction: Transaction
    profiles: ProfileStoreFactory
    fonts: FontStoreFactory
    runtime: BrandRuntime
    safety: SafetyFactory
    assets: AssetService
    storage: Storage
    clock: Clock
    enqueue_sync: EnqueueSync
    enqueue_archive: EnqueueArchive
    logo_url_ttl: timedelta
    image_uploads_enabled: bool
    preview_states: PreviewStateEraser
    dictionary_target: DictionaryTarget | None = None


@dataclass(slots=True)
class Candidate:
    values: dict[str, Any] = field(default_factory=dict[str, Any])

    def palette(self) -> BrandPalette:
        return BrandPalette.model_validate(self.values["palette"])

    def caption_style(self) -> CaptionStyle:
        return CaptionStyle.model_validate(self.values["caption_style"])

    def watermark(self) -> Watermark:
        return Watermark.model_validate(self.values["watermark"])

    def intro(self) -> IntroSpec:
        return IntroSpec.model_validate(self.values["intro"])

    def pronunciations(self) -> list[Pronunciation]:
        return [Pronunciation.model_validate(item) for item in self.values["pronunciations"]]


def dumped(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def tone_of(value: str) -> TonePreset:
    for preset in TONE_PRESETS:
        if preset == value:
            return preset
    return "friendly"


def unique_casefolded(values: Sequence[str]) -> list[str]:
    seen: dict[str, str] = {}
    for value in values:
        seen.setdefault(value.casefold(), value)
    return list(seen.values())


def stored_values(
    request: BrandProfileCreateRequest | BrandProfileUpdateRequest, names: Sequence[str]
) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name in names:
        value = getattr(request, name)
        if name in JSON_FIELDS:
            values[name] = dumped(value)
        elif name == "pronunciations":
            values[name] = [dumped(entry) for entry in value]
        elif name in {"default_hashtags", "banned_words"}:
            values[name] = unique_casefolded(value)
        else:
            values[name] = value
    return values


def profile_values(profile: BrandProfile) -> dict[str, Any]:
    return {
        "name": profile.name,
        "niche": profile.niche,
        "audience": profile.audience,
        "tone_preset": profile.tone_preset,
        "tone_notes": profile.tone_notes,
        "language": profile.language,
        "palette": profile.palette,
        "heading_font": profile.heading_font,
        "body_font": profile.body_font,
        "intro": profile.intro,
        "watermark": profile.watermark,
        "caption_style": profile.caption_style,
        "end_card": profile.end_card,
        "default_hashtags": list(profile.default_hashtags),
        "banned_words": list(profile.banned_words),
        "pronunciations": list(profile.pronunciations),
    }


def contrast_view(report: ContrastReport) -> ContrastReportView:
    return ContrastReportView(
        passes=report.passes,
        checks=[
            ContrastCheckView(
                pair=check.pair,
                foreground=check.foreground,
                background=check.background,
                ratio=check.ratio,
                target=check.target,
                passes=check.passes,
                adjusted=check.adjusted,
            )
            for check in report.checks
        ],
    )


def suggestion_view(suggestion: PaletteSuggestion) -> PaletteSuggestionView:
    total = sum(swatch.count for swatch in suggestion.swatches) or 1
    return PaletteSuggestionView(
        palette=suggestion.palette,
        report=contrast_view(suggestion.report),
        swatches=[SwatchView(color=swatch.hex, share=swatch.count / total) for swatch in suggestion.swatches],
        warnings=list(suggestion.warnings),
    )


def font_view(font: BrandFont) -> BrandFontView:
    return BrandFontView.model_validate(font)


def require_contrast(candidate: Candidate) -> None:
    report = check_brand(candidate.palette(), candidate.caption_style())
    if not report.passes:
        raise PaletteContrastLowError(
            extensions={
                "failures": ";".join(f"{check.pair}:{check.ratio:.3f}<{check.target}" for check in report.failures)
            }
        )


def require_logo_for_features(candidate: Candidate, has_logo: bool) -> None:
    if not has_logo and (candidate.watermark().enabled or candidate.intro().enabled):
        raise BrandLogoRequiredError


def require_unique_terms(entries: Sequence[Pronunciation]) -> None:
    terms = [" ".join(entry.term.casefold().split()) for entry in entries]
    if len(set(terms)) != len(terms):
        raise PronunciationDuplicateError


def require_list_limits(candidate: Candidate, limits: BrandLimits) -> None:
    for name, maximum in (
        ("pronunciations", limits.max_pronunciations),
        ("banned_words", limits.max_banned_words),
    ):
        if len(candidate.values[name]) > maximum:
            raise BrandListTooLongError(extensions={"field": name, "max": maximum})


def text_subjects(values: Mapping[str, Any], user_id: UUID, profile_id: UUID | None) -> list[TextSubject]:
    texts: list[str] = [str(values[name]) for name in TEXT_FIELDS if values.get(name)]
    end_card = values.get("end_card")
    if end_card:
        card = EndCard.model_validate(end_card)
        texts.extend(part for part in (card.cta_text, card.handle, card.url) if part)
    for name in ("default_hashtags", "banned_words"):
        if values.get(name):
            texts.append(LIST_SEPARATOR.join(values[name]))
    subjects = [
        TextSubject(SubjectType.BRAND_TEXT, text, user_id, subject_id=profile_id) for text in texts if text.strip()
    ]
    entries = values.get("pronunciations")
    if entries:
        lines = [
            f"{entry.term}: {entry.spoken_as or ''} {entry.ipa or ''}".strip()
            for entry in (Pronunciation.model_validate(item) for item in entries)
        ]
        subjects.append(
            TextSubject(SubjectType.PRONUNCIATION, LIST_SEPARATOR.join(lines), user_id, subject_id=profile_id)
        )
    return subjects


def disabled_if_no_logo(values: Mapping[str, Any], logo: StoredLogo | None) -> tuple[Watermark, IntroSpec]:
    watermark = Watermark.model_validate(values["watermark"])
    intro = IntroSpec.model_validate(values["intro"])
    if logo is None:
        return watermark.model_copy(update={"enabled": False}), intro.model_copy(update={"enabled": False})
    return watermark, intro


class BrandService:
    def __init__(self, deps: BrandServiceDeps) -> None:
        self._deps = deps

    async def list_profiles(self, user_id: UUID, cursor: Cursor | None, limit: int) -> BrandProfileListing:
        async with self._deps.transaction() as session:
            rows = await self._deps.profiles(session).page(user_id, cursor, limit)
        shown = rows[:limit]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return BrandProfileListing([await self.view_of(row) for row in shown], next_cursor)

    async def get_profile(self, user_id: UUID, profile_id: UUID) -> BrandProfileView:
        async with self._deps.transaction() as session:
            profile = await self._owned(self._deps.profiles(session), user_id, profile_id)
        return await self.view_of(profile)

    async def create_profile(self, user_id: UUID, request: BrandProfileCreateRequest) -> BrandProfileView:
        names = [name for name in BrandProfileCreateRequest.model_fields if name not in {"name", "is_default"}]
        candidate = Candidate({"name": request.name, **stored_values(request, names)})
        async with self._deps.transaction() as session:
            limits = await self._deps.runtime.limits(session)
            await self._require_fonts(session, candidate, set(FONT_FIELDS) | {"caption_style"})
        self._validate(candidate, limits, has_logo=False)
        await self._screen_texts(candidate.values, user_id, None)
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            await store.lock_quota(user_id)
            existing = await store.count(user_id)
            if existing >= limits.max_profiles_per_user:
                raise BrandProfileLimitError(extensions={"maxProfiles": limits.max_profiles_per_user})
            if await store.name_taken(user_id, request.name, None):
                raise BrandProfileNameTakenError
            make_default = request.is_default or existing == 0
            if make_default:
                await store.clear_default(user_id, None)
            values = {key: value for key, value in candidate.values.items() if key != "name"}
            entries = candidate.pronunciations()
            target = self._deps.dictionary_target
            if entries and target is not None:
                values["pronunciation_sync"] = pending_state(target, entries, {})
            profile = await store.insert(NewBrandProfile(user_id, request.name, make_default, values))
            if entries and target is not None:
                self._deps.enqueue_sync(session, user_id, profile.id)
        return await self.view_of(profile)

    async def update_profile(
        self, user_id: UUID, profile_id: UUID, request: BrandProfileUpdateRequest
    ) -> BrandProfileView:
        changed = sorted(request.model_fields_set)
        changes = stored_values(request, changed)
        async with self._deps.transaction() as session:
            limits = await self._deps.runtime.limits(session)
            current = await self._owned(self._deps.profiles(session), user_id, profile_id)
            candidate = Candidate({**profile_values(current), **changes})
            await self._require_fonts(session, candidate, set(changed))
        self._validate(candidate, limits, has_logo=stored_logo_of(current.logo_variants) is not None)
        await self._screen_texts(changes, user_id, profile_id)
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            await store.lock_quota(user_id)
            profile = await self._owned(store, user_id, profile_id, for_update=True)
            if "name" in changes and await store.name_taken(user_id, changes["name"], profile_id):
                raise BrandProfileNameTakenError
            fresh = Candidate({**profile_values(profile), **changes})
            self._validate(fresh, limits, has_logo=stored_logo_of(profile.logo_variants) is not None)
            for name, value in changes.items():
                setattr(profile, name, value)
            target = self._deps.dictionary_target
            if "pronunciations" in changes and target is not None:
                entries = fresh.pronunciations()
                profile.pronunciation_sync = (
                    pending_state(target, entries, profile.pronunciation_sync) if entries else {}
                )
                if entries:
                    self._deps.enqueue_sync(session, user_id, profile.id)
            await store.save(profile)
        return await self.view_of(profile)

    async def delete_profile(self, user_id: UUID, profile_id: UUID) -> None:
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            profile = await self._owned(store, user_id, profile_id, for_update=True)
            state = sync_state_of(profile.pronunciation_sync)
            await self._deps.assets.delete_by_prefix(session, user_id, brand_profile_prefix(user_id, profile_id))
            await store.delete(user_id, profile_id)
            if state is not None and state.dictionary_id is not None:
                self._deps.enqueue_archive(session, state.dictionary_id)
        await self._deps.storage.delete_prefix(brand_preview_prefix(user_id, profile_id))
        await self._deps.preview_states.delete(user_id, profile_id)

    async def set_default(self, user_id: UUID, profile_id: UUID) -> BrandProfileView:
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            await store.lock_quota(user_id)
            profile = await self._owned(store, user_id, profile_id, for_update=True)
            if not profile.is_default:
                await store.clear_default(user_id, profile_id)
                profile.is_default = True
                await store.save(profile)
        return await self.view_of(profile)

    async def logo_limit(self, user_id: UUID, profile_id: UUID) -> int:
        if not self._deps.image_uploads_enabled:
            raise ImageUploadsUnavailableError
        async with self._deps.transaction() as session:
            await self._owned(self._deps.profiles(session), user_id, profile_id)
            return (await self._deps.runtime.limits(session)).logo_max_bytes

    async def upload_logo(self, user_id: UUID, profile_id: UUID, data: bytes) -> BrandProfileView:
        if not self._deps.image_uploads_enabled:
            raise ImageUploadsUnavailableError
        logo_format = sniff_format(data)
        await self._screen_upload(user_id, profile_id, data, media_type_of(logo_format), is_image=logo_format == "png")
        processed = await process_logo(data, logo_format)
        if processed.svg is not None:
            await self._screen_upload(
                user_id, profile_id, processed.renditions.display.png, PNG_MEDIA_TYPE, is_image=True
            )
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            profile = await self._owned(store, user_id, profile_id, for_update=True)
            previous = stored_logo_of(profile.logo_variants)
            stored = await self._store_logo(session, user_id, profile_id, processed)
            profile.logo_asset_id = stored.display.asset_id
            profile.logo_variants = dumped(stored)
            await store.save(profile)
            if previous is not None:
                await self._discard_assets(session, user_id, previous.asset_ids)
        return await self.view_of(profile)

    async def delete_logo(self, user_id: UUID, profile_id: UUID) -> BrandProfileView:
        async with self._deps.transaction() as session:
            store = self._deps.profiles(session)
            profile = await self._owned(store, user_id, profile_id, for_update=True)
            previous = stored_logo_of(profile.logo_variants)
            if previous is not None or profile.logo_asset_id is not None:
                watermark, intro = disabled_if_no_logo(profile_values(profile), None)
                profile.watermark = dumped(watermark)
                profile.intro = dumped(intro)
                profile.logo_asset_id = None
                profile.logo_variants = {}
                await store.save(profile)
                if previous is not None:
                    await self._discard_assets(session, user_id, previous.asset_ids)
        return await self.view_of(profile)

    async def suggest_palette(self, user_id: UUID, profile_id: UUID) -> PaletteSuggestionView:
        async with self._deps.transaction() as session:
            profile = await self._owned(self._deps.profiles(session), user_id, profile_id)
            logo = stored_logo_of(profile.logo_variants)
            if logo is None:
                raise BrandLogoRequiredError
            asset = await self._deps.assets.get(session, user_id, logo.display.asset_id)
        png = await self._deps.assets.read_bytes(asset)
        try:
            suggestion = await asyncio.to_thread(suggest_palette, png)
        except PaletteSourceError as error:
            raise LogoInvalidError(extensions={"reason": error.reason}) from None
        return suggestion_view(suggestion)

    def check_palette(self, request: PaletteCheckRequest) -> ContrastReportView:
        return contrast_view(check_brand(request.palette, request.caption_style))

    async def list_fonts(self) -> BrandFontList:
        async with self._deps.transaction() as session:
            fonts = await self._deps.fonts(session).listed(enabled_only=True)
        return BrandFontList(items=[font_view(font) for font in fonts])

    async def resolve_for_job(self, user_id: UUID, brand_profile_id: UUID | None) -> ResolvedBrand | None:
        async with self._deps.transaction() as session:
            return await self.resolve_in(session, user_id, brand_profile_id)

    async def resolve_in(
        self, session: AsyncSession, user_id: UUID, brand_profile_id: UUID | None
    ) -> ResolvedBrand | None:
        store = self._deps.profiles(session)
        if brand_profile_id is None:
            profile = await store.default_of(user_id)
            if profile is None:
                return None
        else:
            profile = await self._owned(store, user_id, brand_profile_id)
        caption = CaptionStyle.model_validate(profile.caption_style)
        keys = {profile.heading_font, profile.body_font, caption.font}
        fonts = {key: font for key, font in (await self._deps.fonts(session).get_many(keys)).items() if font.is_enabled}
        logo = stored_logo_of(profile.logo_variants)
        values = profile_values(profile)
        watermark, intro = disabled_if_no_logo(values, logo)
        end_card = EndCard.model_validate(profile.end_card)
        tokens = BrandTokens(
            palette=BrandPalette.model_validate(profile.palette),
            heading_family=self._family(fonts, profile.heading_font),
            body_family=self._family(fonts, profile.body_font),
            logo=self._logo_ref(logo),
            watermark=watermark,
            intro=intro,
            end_card=end_card,
            caption_style=caption,
        )
        copy_rules = BrandCopyRules(
            tone_preset=tone_of(profile.tone_preset),
            tone_notes=profile.tone_notes,
            audience=profile.audience,
            niche=profile.niche,
            language=profile.language,
            default_hashtags=list(profile.default_hashtags),
            banned_words=list(profile.banned_words),
            end_card=end_card,
        )
        return ResolvedBrand(
            profile_id=profile.id,
            tokens=tokens,
            copy_rules=copy_rules,
            pronunciation=plan_for(entries_of(profile.pronunciations), profile.pronunciation_sync),
            logo_asset_ids=logo.asset_ids if logo is not None else (),
            caption_family=self._family(fonts, caption.font),
            font_scripts={font.family: tuple(font.scripts) for font in fonts.values()},
        )

    async def view_of(self, profile: BrandProfile) -> BrandProfileView:
        state = sync_state_of(profile.pronunciation_sync)
        return BrandProfileView(
            id=profile.id,
            name=profile.name,
            is_default=profile.is_default,
            niche=profile.niche,
            audience=profile.audience,
            tone_preset=tone_of(profile.tone_preset),
            tone_notes=profile.tone_notes,
            language=profile.language,
            palette=BrandPalette.model_validate(profile.palette),
            heading_font=profile.heading_font,
            body_font=profile.body_font,
            logo=await self._logo_view(stored_logo_of(profile.logo_variants)),
            intro=IntroSpec.model_validate(profile.intro),
            watermark=Watermark.model_validate(profile.watermark),
            caption_style=CaptionStyle.model_validate(profile.caption_style),
            end_card=EndCard.model_validate(profile.end_card),
            default_hashtags=list(profile.default_hashtags),
            banned_words=list(profile.banned_words),
            pronunciations=entries_of(profile.pronunciations),
            pronunciation_sync=PronunciationSyncView(
                status=state.status if state is not None else "none",
                provider=state.provider if state is not None else None,
                synced_at=state.synced_at if state is not None else None,
            ),
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

    def _validate(self, candidate: Candidate, limits: BrandLimits, *, has_logo: bool) -> None:
        require_list_limits(candidate, limits)
        require_unique_terms(candidate.pronunciations())
        require_logo_for_features(candidate, has_logo)
        require_contrast(candidate)
        if candidate.values["tone_preset"] == "custom" and not candidate.values.get("tone_notes"):
            raise BrandListTooLongError(extensions={"field": "tone_notes", "max": 0})

    async def _require_fonts(self, session: AsyncSession, candidate: Candidate, changed: set[str]) -> None:
        keys: set[str] = {candidate.values[name] for name in FONT_FIELDS if name in changed}
        if "caption_style" in changed:
            keys.add(candidate.caption_style().font)
        if not keys:
            return
        found = await self._deps.fonts(session).get_many(keys)
        for key in sorted(keys):
            font = found.get(key)
            if font is None or not font.is_enabled:
                raise BrandFontUnavailableError(extensions={"font": key})

    async def _screen_texts(self, values: Mapping[str, Any], user_id: UUID, profile_id: UUID | None) -> None:
        subjects = text_subjects(values, user_id, profile_id)
        if not subjects:
            return
        async with self._deps.transaction() as session:
            verdicts = await self._deps.safety(session).check_texts(subjects)
        require_allowed(verdicts)

    async def _screen_upload(
        self, user_id: UUID, profile_id: UUID, data: bytes, media_type: str, *, is_image: bool
    ) -> None:
        subject = ImageSubject(SubjectType.LOGO, user_id, subject_id=profile_id)
        async with self._deps.transaction() as session:
            verdict = await self._deps.safety(session).screen_upload(subject, data, media_type, is_image=is_image)
        require_allowed([verdict])

    async def _store_logo(
        self, session: AsyncSession, user_id: UUID, profile_id: UUID, processed: ProcessedLogo
    ) -> StoredLogo:
        token = new_id().hex[:12]
        variants: dict[str, StoredLogoVariant] = {}
        renditions = processed.renditions
        for name, raster in (("display", renditions.display), ("thumbnail", renditions.thumbnail)):
            variants[name] = await self._store_variant(
                session,
                user_id,
                profile_id,
                f"{name}-{token}",
                PNG_EXTENSION,
                raster.png,
                PNG_MEDIA_TYPE,
                (raster.width, raster.height),
                processed.format,
            )
        if processed.svg is not None:
            display = renditions.display
            variants["svg"] = await self._store_variant(
                session,
                user_id,
                profile_id,
                f"svg-{token}",
                SVG_EXTENSION,
                processed.svg.markup.encode("utf-8"),
                media_type_of("svg"),
                (display.width, display.height),
                processed.format,
            )
        return StoredLogo.model_validate(
            {"format": processed.format, "source_sha256": processed.source_sha256, "variants": variants}
        )

    async def _store_variant(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        user_id: UUID,
        profile_id: UUID,
        variant: str,
        extension: str,
        data: bytes,
        content_type: str,
        size: tuple[int, int],
        source_format: LogoFormat,
    ) -> StoredLogoVariant:
        key = brand_logo_key(user_id, profile_id, variant, extension)
        asset = await self._deps.assets.store_bytes(
            session,
            data,
            AssetSpec(
                key=key,
                kind=AssetKind.LOGO,
                content_type=content_type,
                owner_user_id=user_id,
                width=size[0],
                height=size[1],
                metadata={"brandProfileId": str(profile_id), "sourceFormat": source_format},
            ),
        )
        return StoredLogoVariant.model_validate(
            {"asset_id": asset.id, "key": key, "content_type": content_type, "width": size[0], "height": size[1]}
        )

    async def _discard_assets(self, session: AsyncSession, user_id: UUID, asset_ids: Sequence[UUID]) -> None:
        for asset_id in asset_ids:
            await self._deps.assets.delete(session, user_id, asset_id)

    async def _logo_view(self, logo: StoredLogo | None) -> LogoView | None:
        if logo is None:
            return None
        ttl = self._deps.logo_url_ttl
        expires_at: datetime = self._deps.clock.now() + ttl
        svg = logo.variants.get("svg")
        return LogoView(
            asset_id=logo.display.asset_id,
            format=logo.format,
            width=logo.display.width,
            height=logo.display.height,
            url=await self._deps.storage.presigned_get_url(logo.display.key, expires_in=ttl),
            thumbnail_url=await self._deps.storage.presigned_get_url(logo.variants["thumbnail"].key, expires_in=ttl),
            svg_url=await self._deps.storage.presigned_get_url(svg.key, expires_in=ttl) if svg is not None else None,
            expires_at=expires_at,
        )

    def _logo_ref(self, logo: StoredLogo | None) -> LogoRef | None:
        if logo is None:
            return None
        return LogoRef(
            asset_id=logo.display.asset_id,
            width=logo.display.width,
            height=logo.display.height,
            variants={name: variant.asset_id for name, variant in logo.variants.items()},
        )

    @staticmethod
    def _family(fonts: Mapping[str, BrandFont], key: str) -> str:
        font = fonts.get(key)
        if font is None:
            logger.warning("brand.font_fallback", font=key)
            return FALLBACK_FAMILY
        return font.family

    @staticmethod
    async def _owned(
        store: BrandProfileStore, user_id: UUID, profile_id: UUID, *, for_update: bool = False
    ) -> BrandProfile:
        profile = await store.get(user_id, profile_id, for_update=for_update)
        if profile is None:
            raise BrandProfileNotFoundError
        return profile
