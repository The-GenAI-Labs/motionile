import type { BrandFont, BrandProfile } from "@/features/brand/types/brand.types";

export const PROFILE_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de001";
export const SECOND_PROFILE_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de002";
export const LOGO_ASSET_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de003";
export const BRAND_VOICE_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de004";

export const profile = (overrides: Partial<BrandProfile> = {}): BrandProfile => ({
  id: PROFILE_ID,
  name: "Acme Learning",
  isDefault: true,
  niche: "Physics for teenagers",
  audience: "Students aged 14 to 18",
  tonePreset: "friendly",
  toneNotes: null,
  language: "en",
  palette: {
    background: "#0A0A0A",
    surface: "#171717",
    text: "#FAFAFA",
    mutedText: "#A3A3A3",
    accent: "#E5E5E5",
    secondary: "#8A8A8A",
  },
  headingFont: "poppins",
  bodyFont: "inter",
  logo: null,
  intro: { enabled: false, durationMs: 2000, motion: "fade" },
  watermark: { enabled: false, position: "bottom-right", opacityPercent: 40, scalePercent: 10 },
  captionStyle: {
    font: "inter",
    sizePercent: 100,
    textColor: "#FFFFFF",
    background: "box",
    backgroundColor: "#000000",
    backgroundOpacityPercent: 60,
    position: "bottom",
  },
  endCard: {
    enabled: true,
    ctaText: "Follow for more",
    handle: "@acme",
    url: "https://acme.example",
    durationMs: 3000,
    showCredits: true,
  },
  defaultHashtags: ["physics", "learning"],
  bannedWords: ["cheap"],
  pronunciations: [
    { term: "Acme", spokenAs: "ak-mee", ipa: null, caseSensitive: true, wholeWord: true },
  ],
  pronunciationSync: { status: "none", provider: null, syncedAt: null },
  createdAt: "2026-11-01T10:00:00Z",
  updatedAt: "2026-11-01T10:00:00Z",
  ...overrides,
});

export const logo = () => ({
  assetId: LOGO_ASSET_ID,
  format: "png" as const,
  width: 512,
  height: 512,
  url: "https://media.motionile.test/brand/logo.png",
  thumbnailUrl: "https://media.motionile.test/brand/logo-thumb.png",
  svgUrl: null,
  expiresAt: "2026-11-06T12:00:00Z",
});

const font = (
  key: string,
  family: string,
  category: BrandFont["category"],
  scripts: BrandFont["scripts"],
): BrandFont => ({
  key,
  family,
  category,
  scripts,
  weights: [400, 700],
  isVariable: false,
  licenseName: "SIL Open Font License 1.1",
  licenseUrl: "https://openfontlicense.org",
  upstreamUrl: "https://example.com/font",
  sourcePackage: `@fontsource/${key}`,
  sourceVersion: "5.3.0",
});

export const fonts: BrandFont[] = [
  font("inter", "Inter", "sans", ["latin"]),
  font("poppins", "Poppins", "sans", ["latin", "devanagari"]),
  font("fraunces", "Fraunces", "serif", ["latin"]),
];

export const brandSettings = {
  settings: {
    "preferences.languages": ["en", "hi"],
    "brand.max_banned_words": 200,
    "brand.max_pronunciations": 200,
    "brand.logo_max_bytes": 2_097_152,
  },
};
