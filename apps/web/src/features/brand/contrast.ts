import type {
  BrandPalette,
  CaptionStyle,
  ContrastPair,
  PaletteRole,
} from "@/features/brand/types/brand.types";

type Rgb = readonly [number, number, number];

export const TEXT_CONTRAST = 4.5;
export const GRAPHIC_CONTRAST = 3;

const WHITE: Rgb = [255, 255, 255];
const BLACK: Rgb = [0, 0, 0];
const NEAR_BLACK: Rgb = [17, 17, 17];
const SRGB_THRESHOLD = 0.04045;
const HEX_COLOR = /^#[0-9a-fA-F]{6}$/;

export const roleLabels = {
  background: "Background",
  surface: "Surface",
  text: "Text",
  mutedText: "Muted text",
  accent: "Accent",
  secondary: "Secondary",
} as const satisfies Record<PaletteRole, string>;

export const paletteRoles = [
  "background",
  "surface",
  "text",
  "mutedText",
  "accent",
  "secondary",
] as const satisfies readonly PaletteRole[];

const PALETTE_PAIRS: readonly (readonly [PaletteRole, PaletteRole, number])[] = [
  ["text", "background", TEXT_CONTRAST],
  ["text", "surface", TEXT_CONTRAST],
  ["mutedText", "background", TEXT_CONTRAST],
  ["mutedText", "surface", TEXT_CONTRAST],
  ["accent", "background", GRAPHIC_CONTRAST],
  ["accent", "surface", GRAPHIC_CONTRAST],
  ["secondary", "background", GRAPHIC_CONTRAST],
];

export const isHexColor = (value: string): boolean => HEX_COLOR.test(value);

export const parseHex = (color: string): Rgb | null => {
  if (!isHexColor(color)) {
    return null;
  }
  const value = Number.parseInt(color.slice(1), 16);
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
};

const toHex = ([red, green, blue]: Rgb): string =>
  `#${[red, green, blue].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`.toUpperCase();

export const colorInputValue = (value: string): string =>
  (isHexColor(value) ? value : toHex(BLACK)).toLowerCase();

const linear = (channel: number): number => {
  const value = channel / 255;
  return value <= SRGB_THRESHOLD ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
};

export const luminance = ([red, green, blue]: Rgb): number =>
  0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);

export const contrastRatio = (first: Rgb, second: Rgb): number => {
  const one = luminance(first);
  const two = luminance(second);
  return (Math.max(one, two) + 0.05) / (Math.min(one, two) + 0.05);
};

const roundHalfEven = (value: number): number => {
  const floor = Math.floor(value);
  const fraction = value - floor;
  if (Math.abs(fraction - 0.5) < 1e-9) {
    return floor % 2 === 0 ? floor : floor + 1;
  }
  return Math.round(value);
};

export const composite = (top: Rgb, bottom: Rgb, opacity: number): Rgb => {
  const weight = Math.min(Math.max(opacity, 0), 1);
  const mix = (upper: number, lower: number): number =>
    roundHalfEven(upper * weight + lower * (1 - weight));
  return [mix(top[0], bottom[0]), mix(top[1], bottom[1]), mix(top[2], bottom[2])];
};

const onColor = (background: Rgb): Rgb =>
  contrastRatio(WHITE, background) >= contrastRatio(NEAR_BLACK, background) ? WHITE : NEAR_BLACK;

const measured = (
  pair: string,
  label: string,
  foreground: Rgb,
  background: Rgb,
  target: number,
): ContrastPair => {
  const ratio = contrastRatio(foreground, background);
  return {
    pair,
    label,
    foreground: toHex(foreground),
    background: toHex(background),
    ratio,
    target,
    passes: ratio >= target,
  };
};

export const checkPalette = (palette: BrandPalette): ContrastPair[] => {
  const roles: Record<PaletteRole, Rgb | null> = {
    background: parseHex(palette.background),
    surface: parseHex(palette.surface),
    text: parseHex(palette.text),
    mutedText: parseHex(palette.mutedText),
    accent: parseHex(palette.accent),
    secondary: parseHex(palette.secondary),
  };
  const checks = PALETTE_PAIRS.flatMap(([foreground, background, target]) => {
    const top = roles[foreground];
    const bottom = roles[background];
    return top === null || bottom === null
      ? []
      : [
          measured(
            `${foreground}/${background}`,
            `${roleLabels[foreground]} on ${roleLabels[background].toLowerCase()}`,
            top,
            bottom,
            target,
          ),
        ];
  });
  const accent = roles.accent;
  return accent === null
    ? checks
    : [
        ...checks,
        measured(
          "on_accent/accent",
          "Text on the accent colour",
          onColor(accent),
          accent,
          TEXT_CONTRAST,
        ),
      ];
};

export const checkCaptionStyle = (
  style: Pick<
    CaptionStyle,
    "background" | "backgroundColor" | "backgroundOpacityPercent" | "textColor"
  >,
): ContrastPair[] => {
  const text = parseHex(style.textColor);
  if (text === null) {
    return [];
  }
  if (style.background === "none") {
    return [
      measured(
        "caption_text/white_frame",
        "Captions over a white frame",
        text,
        WHITE,
        TEXT_CONTRAST,
      ),
      measured(
        "caption_text/black_frame",
        "Captions over a black frame",
        text,
        BLACK,
        TEXT_CONTRAST,
      ),
    ];
  }
  const fill = parseHex(style.backgroundColor);
  if (fill === null) {
    return [];
  }
  const opacity = style.backgroundOpacityPercent / 100;
  return [
    measured(
      `caption_text/${style.background}_over_white`,
      "Captions over a white frame",
      text,
      composite(fill, WHITE, opacity),
      TEXT_CONTRAST,
    ),
    measured(
      `caption_text/${style.background}_over_black`,
      "Captions over a black frame",
      text,
      composite(fill, BLACK, opacity),
      TEXT_CONTRAST,
    ),
  ];
};

export const formatRatio = (ratio: number): string =>
  `${(Math.floor(ratio * 100) / 100).toFixed(2)}:1`;
