import { describe, expect, it } from "vitest";

import {
  checkCaptionStyle,
  checkPalette,
  colorInputValue,
  composite,
  contrastRatio,
  formatRatio,
  parseHex,
} from "@/features/brand/contrast";
import { brandErrorMessage } from "@/features/brand/errors";
import { brandFontFamily } from "@/features/brand/fonts";
import {
  brandFormSchema,
  buildCreateProfileRequest,
  buildUpdateProfileRequest,
  defaultBrandForm,
  logoFileProblem,
  parseHashtags,
  profileToForm,
  splitList,
} from "@/features/brand/schemas/brand.schema";
import { ApiError } from "@/lib/api/api-error";

import { profile } from "./brand-fixtures";

const limits = { maxBannedWords: 3, maxPronunciations: 2 };

describe("brand contrast", () => {
  it("measures WCAG ratios between hex colours", () => {
    const white = parseHex("#FFFFFF");
    const black = parseHex("#000000");
    expect(white).toEqual([255, 255, 255]);
    expect(parseHex("#12345")).toBeNull();
    expect(white && black ? contrastRatio(white, black) : 0).toBeCloseTo(21, 5);
    expect(formatRatio(4.4999)).toBe("4.49:1");
    expect(colorInputValue("#ABCDEF")).toBe("#abcdef");
    expect(colorInputValue("nope")).toBe("#000000");
  });

  it("composites with half-even rounding like the server", () => {
    expect(composite([255, 255, 255], [0, 0, 0], 0.5)).toEqual([128, 128, 128]);
    expect(composite([1, 3, 5], [0, 0, 0], 0.5)).toEqual([0, 2, 2]);
  });

  it("checks the same palette pairs as the server", () => {
    const checks = checkPalette(profile().palette);
    expect(checks.map((check) => check.pair)).toEqual([
      "text/background",
      "text/surface",
      "mutedText/background",
      "mutedText/surface",
      "accent/background",
      "accent/surface",
      "secondary/background",
      "on_accent/accent",
    ]);
    expect(checks.every((check) => check.passes)).toBe(true);
    const low = checkPalette({ ...profile().palette, text: "#222222" });
    expect(low.find((check) => check.pair === "text/background")?.passes).toBe(false);
  });

  it("checks captions over white and black frames", () => {
    const boxed = checkCaptionStyle(profile().captionStyle);
    expect(boxed.map((check) => check.pair)).toEqual([
      "caption_text/box_over_white",
      "caption_text/box_over_black",
    ]);
    const bare = checkCaptionStyle({ ...profile().captionStyle, background: "none" });
    expect(bare.map((check) => check.passes)).toEqual([false, true]);
  });
});

describe("brand form schema", () => {
  it("parses hashtags without the hash and without duplicates", () => {
    expect(parseHashtags("#Physics physics, #learning\n#STEM")).toEqual([
      "Physics",
      "learning",
      "STEM",
    ]);
    expect(splitList("cheap\n free , \n")).toEqual(["cheap", "free"]);
  });

  it("builds a create request from the defaults in the contract", () => {
    const values = { ...defaultBrandForm(), name: "Studio" };
    const request = buildCreateProfileRequest(values, false);
    expect(request.name).toBe("Studio");
    expect(request.headingFont).toBe("inter");
    expect(request.niche).toBeNull();
    expect(request.defaultHashtags).toEqual([]);
  });

  it("sends only the fields that changed and clears optional text with null", () => {
    const original = profile();
    const unchanged = profileToForm(original);
    expect(buildUpdateProfileRequest(unchanged, original)).toBeNull();
    const edited = {
      ...unchanged,
      niche: "",
      hashtags: "#physics #learning #science",
      palette: { ...unchanged.palette, accent: "#FFD400" },
    };
    expect(buildUpdateProfileRequest(edited, original)).toEqual({
      niche: null,
      palette: { ...original.palette, accent: "#FFD400" },
      defaultHashtags: ["physics", "learning", "science"],
    });
  });

  it("validates lists, pronunciations and links against the limits", () => {
    const schema = brandFormSchema(limits);
    const base = profileToForm(profile());
    expect(schema.safeParse(base).success).toBe(true);
    const tooMany = schema.safeParse({ ...base, bannedWords: "a\nb\nc\nd" });
    expect(tooMany.error?.issues[0]?.message).toBe("Use at most 3 banned words.");
    const duplicate = schema.safeParse({
      ...base,
      pronunciations: [
        { term: "Acme", spokenAs: "ak-mee", ipa: "", caseSensitive: true, wholeWord: true },
        { term: "acme", spokenAs: "ak-me", ipa: "", caseSensitive: true, wholeWord: true },
      ],
    });
    expect(duplicate.error?.issues[0]?.message).toBe("This term is already in the list.");
    const silent = schema.safeParse({
      ...base,
      pronunciations: [
        { term: "Acme", spokenAs: "", ipa: "", caseSensitive: true, wholeWord: true },
      ],
    });
    expect(silent.error?.issues[0]?.message).toBe("Say how it is spoken, or give the IPA.");
    const insecure = schema.safeParse({
      ...base,
      endCard: { ...base.endCard, url: "http://acme.example" },
    });
    expect(insecure.error?.issues[0]?.message).toBe("Use an address that starts with https://.");
    const badColour = schema.safeParse({ ...base, palette: { ...base.palette, text: "white" } });
    expect(badColour.error?.issues[0]?.path).toEqual(["palette", "text"]);
  });

  it("checks logo files before uploading", () => {
    const png = new File(["x"], "logo.png", { type: "image/png" });
    const gif = new File(["x"], "logo.gif", { type: "image/gif" });
    const big = new File([new Uint8Array(3000)], "logo.svg", { type: "image/svg+xml" });
    expect(logoFileProblem(png, 2048)).toBeNull();
    expect(logoFileProblem(gif, 2048)).toBe("Choose a PNG or SVG file.");
    expect(logoFileProblem(big, 2048)).toBe("Choose a logo of 2 KB or less.");
  });
});

describe("brand helpers", () => {
  it("names bundled font families and rejects unexpected keys", () => {
    expect(brandFontFamily("dm-sans")).toBe('"mo-brand-dm-sans", system-ui, sans-serif');
    expect(brandFontFamily('x"; color: red')).toBe("system-ui, sans-serif");
  });

  it("explains brand problem codes", () => {
    const error = new ApiError({
      kind: "http",
      status: 422,
      code: "svg_unsafe",
      title: "Unsafe",
      detail: null,
    });
    expect(brandErrorMessage(error)).toMatch(/Convert text to outlines/);
  });
});
