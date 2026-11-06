import math
from dataclasses import dataclass
from typing import Final

from motionile.engine.brand.contrast import Rgb

SRGB_THRESHOLD: Final = 0.04045
LINEAR_THRESHOLD: Final = 0.0031308
CHANNEL_MAX: Final = 255
FULL_TURN: Final = 360.0
HALF_TURN: Final = 180.0
JUST_NOTICEABLE_DIFFERENCE: Final = 0.02
CHROMA_EPSILON: Final = 0.0001
GAMUT_EPSILON: Final = 1e-6

type Channels = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Oklab:
    lightness: float
    a: float
    b: float


@dataclass(frozen=True, slots=True)
class Oklch:
    lightness: float
    chroma: float
    hue: float

    def with_lightness(self, lightness: float) -> "Oklch":
        return Oklch(lightness, self.chroma, self.hue)

    def with_chroma(self, chroma: float) -> "Oklch":
        return Oklch(self.lightness, chroma, self.hue)


def decode_channel(value: float) -> float:
    return value / 12.92 if value <= SRGB_THRESHOLD else ((value + 0.055) / 1.055) ** 2.4


def encode_channel(value: float) -> float:
    magnitude = abs(value)
    encoded = 12.92 * magnitude if magnitude <= LINEAR_THRESHOLD else 1.055 * magnitude ** (1 / 2.4) - 0.055
    return math.copysign(encoded, value)


def linear_to_oklab(linear: Channels) -> Oklab:
    red, green, blue = linear
    long = 0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue
    medium = 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue
    short = 0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue
    long_, medium_, short_ = (math.copysign(abs(value) ** (1 / 3), value) for value in (long, medium, short))
    return Oklab(
        0.2104542553 * long_ + 0.7936177850 * medium_ - 0.0040720468 * short_,
        1.9779984951 * long_ - 2.4285922050 * medium_ + 0.4505937099 * short_,
        0.0259040371 * long_ + 0.7827717662 * medium_ - 0.8086757660 * short_,
    )


def oklab_to_linear(lab: Oklab) -> Channels:
    long_ = lab.lightness + 0.3963377774 * lab.a + 0.2158037573 * lab.b
    medium_ = lab.lightness - 0.1055613458 * lab.a - 0.0638541728 * lab.b
    short_ = lab.lightness - 0.0894841775 * lab.a - 1.2914855480 * lab.b
    long, medium, short = long_**3, medium_**3, short_**3
    return (
        4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short,
        -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short,
        -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short,
    )


def rgb_to_oklab(rgb: Rgb) -> Oklab:
    red, green, blue = (decode_channel(channel / CHANNEL_MAX) for channel in rgb)
    return linear_to_oklab((red, green, blue))


def oklab_to_srgb(lab: Oklab) -> Channels:
    red, green, blue = (encode_channel(channel) for channel in oklab_to_linear(lab))
    return red, green, blue


def to_oklch(lab: Oklab) -> Oklch:
    chroma = math.hypot(lab.a, lab.b)
    hue = math.degrees(math.atan2(lab.b, lab.a)) % FULL_TURN
    return Oklch(lab.lightness, chroma, hue)


def to_oklab(color: Oklch) -> Oklab:
    radians = math.radians(color.hue)
    return Oklab(color.lightness, color.chroma * math.cos(radians), color.chroma * math.sin(radians))


def rgb_to_oklch(rgb: Rgb) -> Oklch:
    return to_oklch(rgb_to_oklab(rgb))


def in_gamut(srgb: Channels) -> bool:
    return all(-GAMUT_EPSILON <= channel <= 1 + GAMUT_EPSILON for channel in srgb)


def clip(srgb: Channels) -> Channels:
    red, green, blue = (min(max(channel, 0.0), 1.0) for channel in srgb)
    return red, green, blue


def delta_eok(first: Oklab, second: Oklab) -> float:
    return math.dist((first.lightness, first.a, first.b), (second.lightness, second.a, second.b))


def srgb_to_oklab(srgb: Channels) -> Oklab:
    red, green, blue = (decode_channel(channel) for channel in srgb)
    return linear_to_oklab((red, green, blue))


def gamut_map(color: Oklch) -> Channels:
    if color.lightness >= 1:
        return 1.0, 1.0, 1.0
    if color.lightness <= 0:
        return 0.0, 0.0, 0.0
    origin = oklab_to_srgb(to_oklab(color))
    if in_gamut(origin):
        return clip(origin)
    clipped = clip(origin)
    if delta_eok(srgb_to_oklab(clipped), to_oklab(color)) < JUST_NOTICEABLE_DIFFERENCE:
        return clipped
    low, high = 0.0, color.chroma
    low_in_gamut = True
    while high - low > CHROMA_EPSILON:
        chroma = (low + high) / 2
        current = color.with_chroma(chroma)
        candidate = oklab_to_srgb(to_oklab(current))
        if low_in_gamut and in_gamut(candidate):
            low = chroma
            continue
        clipped = clip(candidate)
        error = delta_eok(srgb_to_oklab(clipped), to_oklab(current))
        if error < JUST_NOTICEABLE_DIFFERENCE:
            if JUST_NOTICEABLE_DIFFERENCE - error < CHROMA_EPSILON:
                return clipped
            low_in_gamut = False
            low = chroma
        else:
            high = chroma
    return clipped


def quantize(srgb: Channels) -> Rgb:
    red, green, blue = (round(min(max(channel, 0.0), 1.0) * CHANNEL_MAX) for channel in srgb)
    return red, green, blue


def oklch_to_rgb(color: Oklch) -> Rgb:
    return quantize(gamut_map(color))


def hue_distance(first: float, second: float) -> float:
    difference = abs(first - second) % FULL_TURN
    return FULL_TURN - difference if difference > HALF_TURN else difference
