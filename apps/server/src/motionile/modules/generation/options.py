from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock, SystemClock
from motionile.engine.ai.formats import DEFAULT_VIDEO_TYPE, FormatFieldsValue, FormatSpec, validate_format_fields
from motionile.engine.ai.job_options import (
    DEFAULT_MEDIA_OPTION,
    AspectName,
    JobOptions,
    MediaOption,
    RevisionRequest,
    WebSearchMode,
)
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.ai.scenes.versions import JobWeight
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.modules.brand import BrandProfileNotFoundError
from motionile.modules.generation.charging import (
    ChargingParameters,
    CustomChargingParameters,
    custom_estimate_credits,
    estimate_credits,
)
from motionile.modules.generation.exceptions import (
    AspectNotAllowedError,
    FormatDurationNotAllowedError,
    FormatFieldsInvalidError,
    FormatUnavailableError,
    JobOptionsInvalidError,
    LanguageNotSupportedError,
    PinnedSkillsUnfitError,
    PreviewVoiceNotAllowedError,
    StyleNotFoundError,
)
from motionile.modules.generation.lookups import SqlBrandChoices, SqlFormatChecks, SqlPinChecks, SqlSourceChecks
from motionile.modules.generation.ports import (
    ChosenVoice,
    MusicCheck,
    PinChecks,
    PreferencesLookup,
    SkillLookup,
    SourceChecks,
    UserPreferences,
    VoiceChoices,
)
from motionile.modules.generation.runtime_settings import MediaLimitsSettings, RuntimeSettings
from motionile.modules.generation.schemas import JobOptionsOverrides, JobOptionsRequest
from motionile.modules.skills import PinValidation, ResolvedPin

DEFAULT_STYLE = "minimal-dark"
DEFAULT_LANGUAGE = "en"
DEFAULT_ASPECT: AspectName = "16:9"
ASPECT_NAMES: tuple[AspectName, ...] = ("16:9", "9:16", "1:1")
NO_MEDIA: MediaOption = "none"
FORMAT_CONFLICT = "pin_format_conflict"
CUSTOM_STYLE_REQUIRED = "custom_style_required"


class FormatChecks(Protocol):
    async def format_served(self, session: AsyncSession, slug: str) -> bool: ...

    async def user_format_bases(
        self, session: AsyncSession, user_id: UUID, skill_ids: Sequence[UUID]
    ) -> dict[UUID, str | None]: ...


class BrandChoices(Protocol):
    async def owned(self, session: AsyncSession, user_id: UUID, profile_id: UUID) -> bool: ...

    async def default_for(self, session: AsyncSession, user_id: UUID) -> UUID | None: ...


@dataclass(frozen=True, slots=True)
class PinOutcome:
    style: str | None = None
    format_base: str | None = None


@dataclass(frozen=True, slots=True)
class OptionInputs:
    duration_seconds: int | None = None
    aspects: list[AspectName] | None = None
    style: str | None = None
    voice_id: UUID | None = None
    language: str | None = None
    review_storyboard: bool | None = None
    music_track_id: UUID | None = None
    music_given: bool = False
    subtitles: bool | None = None
    burn_in_subtitles: bool | None = None
    source_ids: list[UUID] | None = None
    web_search: WebSearchMode | None = None
    pinned_skill_ids: list[UUID] | None = None
    show_sources_card: bool | None = None
    preview: bool = False
    video_type: str | None = None
    format_fields: FormatFieldsValue | None = None
    brand_profile_id: UUID | None = None
    use_brand: bool = True
    media: MediaOption | None = None
    custom: bool = False

    @classmethod
    def from_request(cls, request: JobOptionsRequest, *, preview: bool = False) -> "OptionInputs":
        return cls(
            duration_seconds=request.duration_seconds,
            aspects=request.aspects,
            style=request.style,
            voice_id=request.voice_id,
            language=request.language,
            review_storyboard=request.review_storyboard,
            music_track_id=request.music_track_id,
            music_given=True,
            subtitles=request.subtitles,
            burn_in_subtitles=request.burn_in_subtitles,
            source_ids=list(request.source_ids),
            web_search=request.web_search,
            pinned_skill_ids=list(request.pinned_skill_ids),
            show_sources_card=request.show_sources_card,
            preview=preview,
            video_type=request.video_type,
            format_fields=request.format_fields,
            brand_profile_id=request.brand_profile_id,
            use_brand=request.use_brand,
            media=request.media,
        )

    @classmethod
    def from_overrides(cls, overrides: JobOptionsOverrides | None) -> "OptionInputs":
        if overrides is None:
            return cls()
        return cls(
            duration_seconds=overrides.duration_seconds,
            aspects=overrides.aspects,
            style=overrides.style,
            voice_id=overrides.voice_id,
            language=overrides.language,
            review_storyboard=overrides.review_storyboard,
            music_track_id=overrides.music_track_id,
            music_given="music_track_id" in overrides.model_fields_set,
            subtitles=overrides.subtitles,
            burn_in_subtitles=overrides.burn_in_subtitles,
            source_ids=overrides.source_ids,
            web_search=overrides.web_search,
            pinned_skill_ids=overrides.pinned_skill_ids,
            show_sources_card=overrides.show_sources_card,
            media=overrides.media,
        )


def web_search_priced(options: JobOptions) -> bool:
    return not options.preview and options.web_search in ("auto", "on")


def estimate_for(parameters: ChargingParameters, options: JobOptions) -> int:
    return estimate_credits(
        parameters,
        options.duration_seconds,
        len(options.aspects),
        options.voice_is_cloned,
        web_search=web_search_priced(options),
        preview=options.preview,
        generated_images=options.generated_images_reserved,
    )


def auto_repair_of(options: JobOptions) -> bool:
    return options.custom_render is not None and options.custom_render.auto_repair


def custom_estimate_for(
    parameters: ChargingParameters,
    custom: CustomChargingParameters,
    options: JobOptions,
    *,
    auto_repair: bool,
    weight: JobWeight | None = None,
) -> int:
    return custom_estimate_credits(
        parameters,
        custom,
        options.duration_seconds,
        len(options.aspects),
        options.voice_is_cloned,
        auto_repair=auto_repair,
        weight=weight,
        web_search=web_search_priced(options),
    )


def aspect_names(values: list[str]) -> list[AspectName]:
    return [name for name in ASPECT_NAMES if name in values]


class OptionResolver:
    def __init__(  # noqa: PLR0913
        self,
        settings: RuntimeSettings,
        preferences: PreferencesLookup,
        skills: SkillLookup,
        voices: VoiceChoices,
        music: MusicCheck,
        *,
        sources: SourceChecks | None = None,
        pins: PinChecks | None = None,
        formats: FormatChecks | None = None,
        brands: BrandChoices | None = None,
        clock: Clock | None = None,
        format_specs: Mapping[str, FormatSpec] | None = None,
    ) -> None:
        self._settings = settings
        self._preferences = preferences
        self._skills = skills
        self._voices = voices
        self._music = music
        self._sources: SourceChecks = sources or SqlSourceChecks()
        self._pins: PinChecks = pins or SqlPinChecks()
        self._formats: FormatChecks = formats or SqlFormatChecks()
        self._brands: BrandChoices = brands or SqlBrandChoices()
        self._clock: Clock = clock or SystemClock()
        self._format_specs = format_specs

    async def resolve(
        self, session: AsyncSession, user_id: UUID, inputs: OptionInputs, base: JobOptions | None = None
    ) -> JobOptions:
        preferences = await self._preferences.for_user(session, user_id)
        duration = inputs.duration_seconds if inputs.duration_seconds is not None else base_duration(base)
        language = inputs.language or (base.language if base else preferences.language or DEFAULT_LANGUAGE)
        aspects = inputs.aspects or (base.aspects if base else [default_aspect(preferences)])
        source_ids = pick(inputs.source_ids, base.source_ids if base else None, [])
        await self._sources.require_ready(session, user_id, source_ids)
        pinned_ids = pick(inputs.pinned_skill_ids, base.pinned_skill_ids if base else None, [])
        pinned = await self._pinned(session, user_id, pinned_ids, inputs)
        pinned_style = pinned.style
        style = pinned_style or inputs.style or (base.style if base else preferences.default_style or DEFAULT_STYLE)
        await self._check_allowed(session, language, aspects)
        if pinned_style is None and not await self._skills.style_exists(session, style):
            raise StyleNotFoundError
        music = inputs.music_track_id if inputs.music_given or base is None else base.music_track_id
        if music is not None:
            await self._music.require_active(session, music)
        wanted = inputs.voice_id or (base.voice_id if base else None)
        voice = await self._voice(session, user_id, wanted, preferences, language, preview=inputs.preview)
        shaped = await self._shape(session, user_id, inputs, base, pinned, duration)
        return build_options(
            {
                "duration_seconds": duration,
                "aspects": aspects,
                "style": style,
                "voice_id": voice.voice_id,
                "voice_is_cloned": voice.is_cloned,
                "language": language,
                "review_storyboard": pick(inputs.review_storyboard, base.review_storyboard if base else None, False),
                "music_track_id": music,
                "subtitles": pick(
                    inputs.subtitles,
                    base.subtitles if base else None,
                    True if preferences.captions_enabled is None else preferences.captions_enabled,
                ),
                "burn_in_subtitles": pick(inputs.burn_in_subtitles, base.burn_in_subtitles if base else None, False),
                "source_ids": source_ids,
                "pinned_skill_ids": pinned_ids,
                "web_search": self._web_search(inputs, base, preferences),
                "show_sources_card": pick(inputs.show_sources_card, base.show_sources_card if base else None, False),
                "preview": inputs.preview,
                "video_type": shaped.video_type,
                "format_fields": shaped.format_fields,
                "brand_profile_id": shaped.brand_profile_id,
                "media": shaped.media,
                "generated_images_reserved": shaped.generated_images_reserved,
            },
            base,
        )

    async def _shape(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        user_id: UUID,
        inputs: OptionInputs,
        base: JobOptions | None,
        pinned: PinOutcome,
        duration: int,
    ) -> "ShapedOptions":
        if base is not None:
            video_type, fields = base.video_type, base.format_fields
        else:
            video_type, fields = self._video_type(inputs, pinned), inputs.format_fields
        if pinned.format_base is not None and pinned.format_base != video_type:
            raise PinnedSkillsUnfitError(FORMAT_CONFLICT)
        spec = await self._spec(session, video_type)
        if not spec.allows_duration(duration):
            raise FormatDurationNotAllowedError(
                video_type=video_type, minimum=spec.min_duration_s, maximum=spec.max_duration_s
            )
        if base is None:
            issues = validate_format_fields(spec, fields, now=self._clock.now())
            if issues:
                raise FormatFieldsInvalidError(issues)
        plain = inputs.preview or inputs.custom
        media = NO_MEDIA if plain else inputs.media or (base.media if base else DEFAULT_MEDIA_OPTION)
        brand = None if plain else await self._brand(session, user_id, inputs, base)
        reserved = 0 if plain else images_to_reserve(spec, media, await self._settings.media_limits(session))
        return ShapedOptions(video_type, fields, brand, media, reserved)

    @staticmethod
    def _video_type(inputs: OptionInputs, pinned: PinOutcome) -> str:
        if inputs.video_type is not None:
            return inputs.video_type
        return pinned.format_base or DEFAULT_VIDEO_TYPE

    async def _spec(self, session: AsyncSession, video_type: str) -> FormatSpec:
        specs = self._format_specs if self._format_specs is not None else shipped_format_specs()
        spec = specs.get(video_type)
        if spec is None:
            raise FormatUnavailableError(video_type)
        if video_type != DEFAULT_VIDEO_TYPE and not await self._formats.format_served(session, video_type):
            raise FormatUnavailableError(video_type)
        return spec

    async def _brand(
        self, session: AsyncSession, user_id: UUID, inputs: OptionInputs, base: JobOptions | None
    ) -> UUID | None:
        if base is not None:
            return base.brand_profile_id
        if not inputs.use_brand:
            return None
        if inputs.brand_profile_id is not None:
            if not await self._brands.owned(session, user_id, inputs.brand_profile_id):
                raise BrandProfileNotFoundError
            return inputs.brand_profile_id
        return await self._brands.default_for(session, user_id)

    @staticmethod
    def _web_search(inputs: OptionInputs, base: JobOptions | None, preferences: UserPreferences) -> WebSearchMode:
        if inputs.preview:
            if inputs.web_search not in (None, "off"):
                raise JobOptionsInvalidError("A preview does not search the web.")
            return "off"
        inherited = base.web_search if base else None
        return inputs.web_search or inherited or preferences.web_search_default

    async def _pinned(
        self, session: AsyncSession, user_id: UUID, pinned_ids: list[UUID], inputs: OptionInputs
    ) -> PinOutcome:
        if inputs.preview and len(pinned_ids) != 1:
            raise JobOptionsInvalidError("A preview pins exactly one skill.")
        if not pinned_ids:
            return PinOutcome()
        budget = await self._settings.skill_token_budget(session)
        validation = await self._pins.validate(session, user_id, pinned_ids, budget)
        if validation.failure is not None:
            raise PinnedSkillsUnfitError(validation.failure.code.value, validation.failure.skill_id)
        if inputs.preview and not all(pin.is_user for pin in validation.pins):
            raise PinnedSkillsUnfitError("preview_needs_own_skill", pinned_ids[0])
        if inputs.custom and not all(pin.is_user and pin.layer is SkillLayer.STYLE for pin in validation.pins):
            raise PinnedSkillsUnfitError(CUSTOM_STYLE_REQUIRED, pinned_ids[0])
        style = next((pin.slug for pin in validation.pins if pin.layer is SkillLayer.STYLE), None)
        if style is not None and inputs.style is not None and inputs.style != style:
            raise PinnedSkillsUnfitError("pin_style_conflict")
        return PinOutcome(style=style, format_base=await self._format_base(session, user_id, validation))

    async def custom_style(self, session: AsyncSession, user_id: UUID, skill_id: UUID, slug: str) -> ResolvedPin:
        budget = await self._settings.skill_token_budget(session)
        validation = await self._pins.validate(session, user_id, [skill_id], budget)
        if validation.failure is not None:
            raise PinnedSkillsUnfitError(validation.failure.code.value, validation.failure.skill_id)
        pin = next(iter(validation.pins), None)
        if pin is None or not pin.is_user or pin.layer is not SkillLayer.STYLE or pin.slug != slug:
            raise PinnedSkillsUnfitError(CUSTOM_STYLE_REQUIRED, skill_id)
        return pin

    async def _format_base(self, session: AsyncSession, user_id: UUID, validation: PinValidation) -> str | None:
        format_pins = [pin.skill_id for pin in validation.pins if pin.layer is SkillLayer.FORMAT and pin.is_user]
        if not format_pins:
            return None
        bases = await self._formats.user_format_bases(session, user_id, format_pins)
        base = bases.get(format_pins[0])
        if base is None:
            raise PinnedSkillsUnfitError(FORMAT_CONFLICT, format_pins[0])
        return base

    async def _check_allowed(self, session: AsyncSession, language: str, aspects: list[AspectName]) -> None:
        if language not in await self._settings.languages(session):
            raise LanguageNotSupportedError
        allowed = await self._settings.aspects(session)
        if any(aspect not in allowed for aspect in aspects):
            raise AspectNotAllowedError

    async def _voice(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        wanted: UUID | None,
        preferences: UserPreferences,
        language: str,
        *,
        preview: bool,
    ) -> ChosenVoice:
        if wanted is not None:
            chosen = await self._voices.choose(session, user_id, wanted)
            if preview and chosen.is_cloned:
                raise PreviewVoiceNotAllowedError
            return chosen
        return await self._voices.default_for(
            session, user_id, preferences.default_voice_id, language, built_in_only=preview
        )


@dataclass(frozen=True, slots=True)
class ShapedOptions:
    video_type: str
    format_fields: FormatFieldsValue | None
    brand_profile_id: UUID | None
    media: MediaOption
    generated_images_reserved: int


def images_to_reserve(spec: FormatSpec, media: MediaOption, limits: MediaLimitsSettings) -> int:
    if media != "auto" or not limits.enabled or not limits.generation_enabled:
        return 0
    return max(0, min(spec.max_media_requests, limits.max_generated_images_per_job))


def pick[ValueT](explicit: ValueT | None, inherited: ValueT | None, fallback: ValueT) -> ValueT:
    if explicit is not None:
        return explicit
    return inherited if inherited is not None else fallback


def base_duration(base: JobOptions | None) -> int:
    if base is None:
        raise JobOptionsInvalidError("The duration is required.")
    return base.duration_seconds


def default_aspect(preferences: UserPreferences) -> AspectName:
    names = aspect_names([preferences.default_aspect] if preferences.default_aspect else [])
    return names[0] if names else DEFAULT_ASPECT


def build_options(values: dict[str, object], base: JobOptions | None = None) -> JobOptions:
    try:
        return base.with_changes(values) if base is not None else JobOptions.model_validate(values)
    except ValidationError as error:
        raise JobOptionsInvalidError(f"The options are invalid: {error.error_count()} problem(s).") from None


def with_revision(options: JobOptions, revision: RevisionRequest | None) -> JobOptions:
    return options.model_copy(update={"revision": revision})
