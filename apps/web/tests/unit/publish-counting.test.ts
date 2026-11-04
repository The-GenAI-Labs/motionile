import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  composedCaption,
  countGraphemes,
  countText,
  countXWeighted,
  exceedsLimit,
  findUrls,
  splitGraphemes,
  truncateToLimit,
} from "@/features/publish-composer/counting";
import { X_MAX_WEIGHTED_LENGTH, X_URL_LENGTH } from "@/features/publish-composer/counting-tables";

interface ParityCase {
  text: string;
  characters: number;
  utf16: number;
  graphemes: number;
  bytes: number;
  x_weighted: number;
  urls: string[];
}

const fixture = JSON.parse(
  readFileSync(
    resolve(process.cwd(), "..", "..", "tests", "fixtures", "publishing", "counting-parity.json"),
    "utf8",
  ),
) as { cases: ParityCase[] };

const label = (text: string): string =>
  JSON.stringify(text.length > 40 ? `${text.slice(0, 40)}…` : text);

describe("counting parity with the server", () => {
  it("loads the shared fixture", () => {
    expect(fixture.cases.length).toBeGreaterThan(90);
  });

  it.each(fixture.cases.map((item) => [label(item.text), item] as const))(
    "counts %s like the server",
    (_name, item) => {
      expect(countText("characters", item.text)).toBe(item.characters);
      expect(countText("utf16", item.text)).toBe(item.utf16);
      expect(countText("graphemes", item.text)).toBe(item.graphemes);
      expect(countText("bytes", item.text)).toBe(item.bytes);
      expect(countText("x_weighted", item.text)).toBe(item.x_weighted);
      expect(findUrls(item.text).map(([start, end]) => item.text.slice(start, end))).toEqual(
        item.urls,
      );
    },
  );
});

describe("counting rules", () => {
  it("counts every URL as the fixed X length whatever its length", () => {
    const long = `https://example.com/${"p".repeat(400)}`;
    expect(countXWeighted(long)).toBe(X_URL_LENGTH);
    expect(countXWeighted(`see ${long} now`)).toBe(X_URL_LENGTH + "see  now".length);
  });

  it("weighs CJK as two and an emoji sequence as two", () => {
    expect(countXWeighted("你好")).toBe(4);
    expect(countXWeighted("\u{1F468}‍\u{1F469}‍\u{1F467}")).toBe(2);
    expect(countXWeighted("café")).toBe(4);
  });

  it("normalizes to NFC before weighing", () => {
    expect(countXWeighted("é".repeat(3))).toBe(3);
  });

  it("keeps the X limit at 280 weighted characters", () => {
    expect(exceedsLimit("x_weighted", "a".repeat(X_MAX_WEIGHTED_LENGTH), 280)).toBe(false);
    expect(exceedsLimit("x_weighted", "a".repeat(X_MAX_WEIGHTED_LENGTH + 1), 280)).toBe(true);
    expect(exceedsLimit("x_weighted", "你".repeat(141), 280)).toBe(true);
  });

  it("counts UTF-8 bytes for YouTube-style limits and UTF-16 units for TikTok-style limits", () => {
    expect(exceedsLimit("bytes", `${"a".repeat(4999)}é`, 5000)).toBe(true);
    expect(exceedsLimit("characters", `${"a".repeat(4999)}é`, 5000)).toBe(false);
    expect(exceedsLimit("utf16", "\u{1F600}".repeat(1101), 2200)).toBe(true);
    expect(exceedsLimit("utf16", "\u{1F600}".repeat(1100), 2200)).toBe(false);
  });

  it("segments graphemes with Intl.Segmenter", () => {
    expect(splitGraphemes("a\u{1F468}‍\u{1F469}b")).toEqual(["a", "\u{1F468}‍\u{1F469}", "b"]);
    expect(countGraphemes("\u{1F1EE}\u{1F1F3}\u{1F1EE}\u{1F1F3}")).toBe(2);
  });

  it("appends hashtags to video captions but not to article summaries", () => {
    expect(composedCaption("video", "Tides explained", ["science", "tides"])).toBe(
      "Tides explained\n\n#science #tides",
    );
    expect(composedCaption("video", "", ["science"])).toBe("#science");
    expect(composedCaption("video", "Tides", [])).toBe("Tides");
    expect(composedCaption("article", "Tides", ["science"])).toBe("Tides");
  });

  it("truncates at the last grapheme that fits and reports the cut text", () => {
    expect(truncateToLimit("characters", "hello", 10)).toEqual({ kept: "hello", cut: "" });
    expect(truncateToLimit("characters", "hello world", 5)).toEqual({
      kept: "hello",
      cut: " world",
    });
    const family = "\u{1F468}‍\u{1F469}‍\u{1F467}";
    expect(truncateToLimit("utf16", `ab${family}`, 5)).toEqual({ kept: "ab", cut: family });
    expect(truncateToLimit("x_weighted", `${"a".repeat(279)}你`, 280).kept).toBe("a".repeat(279));
  });
});
