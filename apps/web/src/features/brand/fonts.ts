export const BRAND_FONTS_STYLESHEET = "/fonts/brand/brand-fonts.css";

const FONT_KEY = /^[a-z0-9]+(-[a-z0-9]+)*$/;

export const brandFontFamily = (key: string): string =>
  FONT_KEY.test(key) ? `"mo-brand-${key}", system-ui, sans-serif` : "system-ui, sans-serif";

export const DEVANAGARI_SAMPLE = "नमस्ते, यह एक नमूना है";
export const LATIN_SAMPLE = "The quick brown fox jumps over the lazy dog 0123";
