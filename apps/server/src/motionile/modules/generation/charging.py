from dataclasses import dataclass

from motionile.engine.ai.scenes.versions import JobWeight
from motionile.engine.provenance import AiDisclosure

PERCENT = 100
MILLISECONDS_PER_SECOND = 1_000


@dataclass(frozen=True, slots=True)
class ChargingParameters:
    base_credits: int
    credits_per_second: int
    extra_aspect_percent: int
    cloned_voice_premium: int
    web_search_credits: int
    preview_credits: int
    generated_image_credits: int = 0
    library_weight_percent: int = 0

    def __post_init__(self) -> None:
        smallest = min(
            self.base_credits,
            self.credits_per_second,
            self.extra_aspect_percent,
            self.cloned_voice_premium,
            self.web_search_credits,
            self.preview_credits,
            self.generated_image_credits,
            self.library_weight_percent,
        )
        if smallest < 0:
            raise ValueError("charging parameters must not be negative")


@dataclass(frozen=True, slots=True)
class CustomChargingParameters:
    base_credits: int
    credits_per_second: int
    repair_percent: int

    def __post_init__(self) -> None:
        if min(self.base_credits, self.credits_per_second, self.repair_percent) < 0:
            raise ValueError("custom charging parameters must not be negative")


@dataclass(frozen=True, slots=True)
class CompletionFacts:
    generated_images: int = 0
    brand_ms: int = 0
    card_ms: int = 0
    ai_disclosure: AiDisclosure | None = None

    def __post_init__(self) -> None:
        if min(self.generated_images, self.brand_ms, self.card_ms) < 0:
            raise ValueError("completion facts must not be negative")


def media_credits(parameters: ChargingParameters, generated_images: int) -> int:
    if generated_images < 0:
        raise ValueError("generated images must not be negative")
    return parameters.generated_image_credits * generated_images


def charged_duration_ms(final_duration_ms: int, brand_ms: int) -> int:
    return max(final_duration_ms - brand_ms, 0)


def ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def library_factor(parameters: ChargingParameters, weight: JobWeight | None) -> tuple[int, int]:
    if weight is None or weight.scenes == 0:
        return 1, 1
    denominator = PERCENT * weight.scenes
    return denominator + parameters.library_weight_percent * weight.units_above_baseline, denominator


def scaled_subtotal(parameters: ChargingParameters, subtotal: int, aspect_count: int, weight: JobWeight | None) -> int:
    numerator, denominator = library_factor(parameters, weight)
    aspects = PERCENT + parameters.extra_aspect_percent * (aspect_count - 1)
    return ceil_div(subtotal * aspects * numerator, PERCENT * denominator)


def custom_estimate_credits(  # noqa: PLR0913
    parameters: ChargingParameters,
    custom: CustomChargingParameters,
    seconds: int,
    aspect_count: int,
    cloned_voice: bool,
    *,
    auto_repair: bool,
    weight: JobWeight | None = None,
    web_search: bool = False,
) -> int:
    if seconds < 0:
        raise ValueError("seconds must not be negative")
    if aspect_count < 1:
        raise ValueError("a video has at least one aspect")
    subtotal = custom.base_credits + custom.credits_per_second * seconds
    total = scaled_subtotal(parameters, subtotal, aspect_count, weight)
    if auto_repair:
        total += ceil_div(total * custom.repair_percent, PERCENT)
    if cloned_voice:
        total += parameters.cloned_voice_premium
    if web_search:
        total += parameters.web_search_credits
    return total


def custom_charge_for(  # noqa: PLR0913
    parameters: ChargingParameters,
    custom: CustomChargingParameters,
    final_duration_ms: int,
    aspect_count: int,
    cloned_voice: bool,
    *,
    reserved: int,
    auto_repair: bool,
    weight: JobWeight | None = None,
    web_search: bool = False,
) -> int:
    if final_duration_ms < 0:
        raise ValueError("the final duration must not be negative")
    seconds = ceil_div(final_duration_ms, MILLISECONDS_PER_SECOND)
    formula = custom_estimate_credits(
        parameters,
        custom,
        seconds,
        aspect_count,
        cloned_voice,
        auto_repair=auto_repair,
        weight=weight,
        web_search=web_search,
    )
    return min(formula, reserved)


def estimate_credits(  # noqa: PLR0913
    parameters: ChargingParameters,
    seconds: int,
    aspect_count: int,
    cloned_voice: bool,
    *,
    web_search: bool = False,
    preview: bool = False,
    generated_images: int = 0,
    weight: JobWeight | None = None,
) -> int:
    if seconds < 0:
        raise ValueError("seconds must not be negative")
    if aspect_count < 1:
        raise ValueError("a video has at least one aspect")
    if preview:
        return parameters.preview_credits
    subtotal = parameters.base_credits + parameters.credits_per_second * seconds
    total = scaled_subtotal(parameters, subtotal, aspect_count, weight)
    if cloned_voice:
        total += parameters.cloned_voice_premium
    if web_search:
        total += parameters.web_search_credits
    return total + media_credits(parameters, generated_images)


def charge_for(  # noqa: PLR0913
    parameters: ChargingParameters,
    final_duration_ms: int,
    aspect_count: int,
    cloned_voice: bool,
    reserved: int,
    *,
    web_search: bool = False,
    preview: bool = False,
    generated_images: int = 0,
) -> int:
    if final_duration_ms < 0:
        raise ValueError("the final duration must not be negative")
    seconds = ceil_div(final_duration_ms, MILLISECONDS_PER_SECOND)
    formula = estimate_credits(
        parameters,
        seconds,
        aspect_count,
        cloned_voice,
        web_search=web_search,
        preview=preview,
        generated_images=generated_images,
    )
    return min(formula, reserved)


def charge_cap(parameters: ChargingParameters, reserved: int, *, web_search_priced: bool, searched: bool) -> int:
    if web_search_priced and not searched:
        return max(reserved - parameters.web_search_credits, 0)
    return reserved
