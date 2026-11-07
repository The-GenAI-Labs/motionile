import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";

import { describe, expect, it } from "vitest";
import { z } from "zod";

const repository = join(process.cwd(), "..", "..");
const runtimeManifest = join(
  repository,
  "apps",
  "server",
  "src",
  "motionile",
  "engine",
  "render",
  "runtime",
  "v1_1",
  "manifest.json",
);
const formatSpec = join(
  repository,
  "apps",
  "server",
  "src",
  "motionile",
  "engine",
  "ai",
  "formats",
  "spec.py",
);
const brandFonts = join(process.cwd(), "public", "fonts", "brand");
const formatImages = join(process.cwd(), "public", "images", "formats");

const manifestSchema = z.object({
  files: z.array(z.object({ path: z.string(), sha256: z.string() })),
  fonts: z.object({
    subsets: z.record(z.string(), z.string()),
    families: z.array(
      z.object({
        key: z.string(),
        licensePath: z.string(),
        files: z.array(
          z.object({
            path: z.string(),
            script: z.string(),
            weight: z.string(),
            sha256: z.string(),
          }),
        ),
      }),
    ),
  }),
});

const manifest = manifestSchema.parse(JSON.parse(readFileSync(runtimeManifest, "utf8")));

const sha256 = (path: string): string =>
  createHash("sha256").update(readFileSync(path)).digest("hex");

describe("bundled brand fonts", () => {
  it("copies every runtime font file byte for byte", () => {
    const files = manifest.fonts.families.flatMap((family) => family.files);
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      expect(sha256(join(brandFonts, basename(file.path))), file.path).toBe(file.sha256);
    }
  });

  it("ships the licence of every font family", () => {
    const hashes = new Map(manifest.files.map((file) => [file.path, file.sha256]));
    for (const family of manifest.fonts.families) {
      expect(sha256(join(brandFonts, basename(family.licensePath))), family.key).toBe(
        hashes.get(family.licensePath),
      );
    }
  });

  it("declares one face per file with the runtime subset ranges", () => {
    const collapse = (text: string): string => text.replace(/\s+/g, " ");
    const stylesheet = collapse(readFileSync(join(brandFonts, "brand-fonts.css"), "utf8"));
    for (const family of manifest.fonts.families) {
      for (const file of family.files) {
        const face = [
          "@font-face {",
          `  font-family: "mo-brand-${family.key}";`,
          "  font-style: normal;",
          "  font-display: swap;",
          `  font-weight: ${file.weight};`,
          `  src: url("/fonts/brand/${basename(file.path)}") format("woff2");`,
          `  unicode-range: ${manifest.fonts.subsets[file.script] ?? ""};`,
          "}",
        ].join(" ");
        expect(stylesheet).toContain(collapse(face));
      }
    }
    expect(stylesheet.match(/@font-face/g)).toHaveLength(
      manifest.fonts.families.flatMap((family) => family.files).length,
    );
  });

  it("contains nothing but the fonts, their licences and the stylesheet", () => {
    const expected = new Set([
      "brand-fonts.css",
      ...manifest.fonts.families.flatMap((family) => [
        basename(family.licensePath),
        ...family.files.map((file) => basename(file.path)),
      ]),
    ]);
    expect(new Set(readdirSync(brandFonts))).toEqual(expected);
  });
});

describe("video type thumbnails", () => {
  const slugs = [
    ...(/FORMAT_SLUGS[^(]*\(([^)]*)\)/.exec(readFileSync(formatSpec, "utf8"))?.[1] ?? "").matchAll(
      /"([a-z0-9-]+)"/g,
    ),
  ].map((match) => match[1] ?? "");

  it("has one small WebP image per built-in video type", () => {
    expect(slugs).toHaveLength(11);
    expect(new Set(readdirSync(formatImages))).toEqual(
      new Set(slugs.map((slug) => `${slug}.webp`)),
    );
    for (const slug of slugs) {
      const bytes = readFileSync(join(formatImages, `${slug}.webp`));
      expect(bytes.subarray(0, 4).toString("latin1")).toBe("RIFF");
      expect(bytes.subarray(8, 12).toString("latin1")).toBe("WEBP");
      expect(bytes.length).toBeLessThan(16_384);
    }
  });
});
