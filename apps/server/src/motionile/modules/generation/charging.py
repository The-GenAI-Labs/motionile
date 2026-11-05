from dataclasses import dataclass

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

    def __post_init__(self) -> None:
        smallest = min(
            self.base_credits,
            self.credits_per_second,
            self.extra_aspect_percent,
            self.cloned_voice_premium,
            self.web_search_credits,
            self.preview_credits,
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


def ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def custom_estimate_credits(  # noqa: PLR0913
    parameters: ChargingParameters,
    custom: CustomChargingParameters,
    seconds: int,
    aspect_count: int,
    cloned_voice: bool,
    *,
    auto_repair: bool,
) -> int:
    if seconds < 0:
        raise ValueError("seconds must not be negative")
    if aspect_count < 1:
        raise ValueError("a video has at least one aspect")
    subtotal = custom.base_credits + custom.credits_per_second * seconds
    total = ceil_div(subtotal * (PERCENT + parameters.extra_aspect_percent * (aspect_count - 1)), PERCENT)
    if auto_repair:
        total += ceil_div(total * custom.repair_percent, PERCENT)
    if cloned_voice:
        total += parameters.cloned_voice_premium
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
) -> int:
    if final_duration_ms < 0:
        raise ValueError("the final duration must not be negative")
    seconds = ceil_div(final_duration_ms, MILLISECONDS_PER_SECOND)
    formula = custom_estimate_credits(parameters, custom, seconds, aspect_count, cloned_voice, auto_repair=auto_repair)
    return min(formula, reserved)


def estimate_credits(  # noqa: PLR0913
    parameters: ChargingParameters,
    seconds: int,
    aspect_count: int,
    cloned_voice: bool,
    *,
    web_search: bool = False,
    preview: bool = False,
) -> int:
    if seconds < 0:
        raise ValueError("seconds must not be negative")
    if aspect_count < 1:
        raise ValueError("a video has at least one aspect")
    if preview:
        return parameters.preview_credits
    subtotal = parameters.base_credits + parameters.credits_per_second * seconds
    scaled = subtotal * (PERCENT + parameters.extra_aspect_percent * (aspect_count - 1))
    total = ceil_div(scaled, PERCENT)
    if cloned_voice:
        total += parameters.cloned_voice_premium
    if web_search:
        total += parameters.web_search_credits
    return total


def charge_for(  # noqa: PLR0913
    parameters: ChargingParameters,
    final_duration_ms: int,
    aspect_count: int,
    cloned_voice: bool,
    reserved: int,
    *,
    web_search: bool = False,
    preview: bool = False,
) -> int:
    if final_duration_ms < 0:
        raise ValueError("the final duration must not be negative")
    seconds = ceil_div(final_duration_ms, MILLISECONDS_PER_SECOND)
    formula = estimate_credits(parameters, seconds, aspect_count, cloned_voice, web_search=web_search, preview=preview)
    return min(formula, reserved)


def charge_cap(parameters: ChargingParameters, reserved: int, *, web_search_priced: bool, searched: bool) -> int:
    if web_search_priced and not searched:
        return max(reserved - parameters.web_search_credits, 0)
    return reserved
