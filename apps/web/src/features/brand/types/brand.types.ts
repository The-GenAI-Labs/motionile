import type {
  zBrandFontView,
  zBrandPaletteOutput,
  zBrandPreviewStillView,
  zBrandPreviewView,
  zBrandProfileCreateRequest,
  zBrandProfilePage,
  zBrandProfileUpdateRequest,
  zBrandProfileView,
  zCaptionStyleOutput,
  zContrastReportView,
  zEndCard,
  zIntroSpec,
  zPaletteSuggestionView,
  zPronunciation,
  zPronunciationPreviewRequest,
  zPronunciationPreviewView,
  zTonePreset,
  zWatermark,
  zWatermarkPosition,
} from "@motionile/api-contract";
import type { z } from "zod";

export type BrandProfile = z.output<typeof zBrandProfileView>;
export type BrandProfilePage = z.output<typeof zBrandProfilePage>;
export type BrandProfileCreateInput = z.input<typeof zBrandProfileCreateRequest>;
export type BrandProfileUpdateInput = z.input<typeof zBrandProfileUpdateRequest>;
export type BrandFont = z.output<typeof zBrandFontView>;
export type BrandPalette = z.output<typeof zBrandPaletteOutput>;
export type PaletteRole = keyof BrandPalette;
export type CaptionStyle = z.output<typeof zCaptionStyleOutput>;
export type IntroSpec = z.output<typeof zIntroSpec>;
export type EndCard = z.output<typeof zEndCard>;
export type Watermark = z.output<typeof zWatermark>;
export type WatermarkPosition = z.output<typeof zWatermarkPosition>;
export type Pronunciation = z.output<typeof zPronunciation>;
export type TonePreset = z.output<typeof zTonePreset>;
export type ContrastReport = z.output<typeof zContrastReportView>;
export type PaletteSuggestion = z.output<typeof zPaletteSuggestionView>;
export type PronunciationPreviewInput = z.input<typeof zPronunciationPreviewRequest>;
export type PronunciationPreview = z.output<typeof zPronunciationPreviewView>;
export type BrandRenderPreview = z.output<typeof zBrandPreviewView>;
export type BrandPreviewStill = z.output<typeof zBrandPreviewStillView>;

export interface ContrastPair {
  pair: string;
  label: string;
  foreground: string;
  background: string;
  ratio: number;
  target: number;
  passes: boolean;
}
