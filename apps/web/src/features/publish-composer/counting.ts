import type { zContentKind, zCountingMethod } from "@motionile/api-contract";
import type { z } from "zod";

import {
  COUNTRY_TLD_PATTERN,
  GENERIC_TLD_PATTERN,
  KEYCAP,
  KEYCAP_BASES,
  PATH_REQUIRED_TLDS,
  URL_PATH_ENDING_CHARACTERS,
  URL_PATH_EXCLUDED,
  URL_PATH_TRAILING_TRIM,
  URL_PRECEDING_EXCLUDED,
  X_DEFAULT_WEIGHT,
  X_NARROW_RANGES,
  X_NARROW_WEIGHT,
  X_URL_LENGTH,
} from "@/features/publish-composer/counting-tables";

export type CountingMethod = z.output<typeof zCountingMethod>;
export type ContentKind = z.output<typeof zContentKind>;

const ALNUM = "[\\p{L}\\p{N}]";
const LETTER = "[\\p{L}\\p{Nl}\\p{No}]";

const URL_PATTERN = new RegExp(
  `(?<![${URL_PRECEDING_EXCLUDED}])` +
    "(?<scheme>https?://)?" +
    `(?<host>(?:${ALNUM}(?:[\\p{L}\\p{N}_-]*${ALNUM})?\\.)+(?<tld>xn--[a-z0-9-]{2,59}|${LETTER}{2,63}))` +
    `(?![\\p{L}\\p{N}_@])` +
    "(?<port>:\\p{Nd}{1,5}(?!\\p{Nd}))?" +
    `(?<path>[/?#][^\\s<>"${URL_PATH_EXCLUDED}]*)?`,
  "giu",
);

const TLD_PATTERN = new RegExp(`^(?:${GENERIC_TLD_PATTERN}|${COUNTRY_TLD_PATTERN})$`, "iu");
const PICTOGRAPHIC = /\p{Extended_Pictographic}/u;
const REGIONAL_INDICATOR = /[\u{1F1E6}-\u{1F1FF}]/u;

let cachedSegmenter: Intl.Segmenter | null = null;

const segmenter = (): Intl.Segmenter => {
  cachedSegmenter ??= new Intl.Segmenter("en", { granularity: "grapheme" });
  return cachedSegmenter;
};

export const splitGraphemes = (text: string): string[] =>
  Array.from(segmenter().segment(text), (part) => part.segment);

export const countGraphemes = (text: string): number => splitGraphemes(text).length;

export const countCharacters = (text: string): number => Array.from(text).length;

export const countUtf16Units = (text: string): number => text.length;

export const countUtf8Bytes = (text: string): number => new TextEncoder().encode(text).length;

const endsUrl = (last: string, trimmed: string): boolean => {
  if (last === ")") {
    return trimmed.split("(").length >= trimmed.split(")").length;
  }
  return (
    !URL_PATH_TRAILING_TRIM.includes(last) &&
    (/[\p{L}\p{N}]/u.test(last) || URL_PATH_ENDING_CHARACTERS.includes(last))
  );
};

const trimPath = (path: string): string => {
  let trimmed = path;
  while (trimmed !== "") {
    const last = trimmed.at(-1) ?? "";
    if (endsUrl(last, trimmed)) {
      break;
    }
    trimmed = trimmed.slice(0, -1);
  }
  return trimmed;
};

const isUrlCandidate = (scheme: string | undefined, tld: string, path: string): boolean => {
  if (scheme !== undefined || tld.startsWith("xn--")) {
    return true;
  }
  if (!TLD_PATTERN.test(tld)) {
    return false;
  }
  return path !== "" || !PATH_REQUIRED_TLDS.has(tld);
};

export const findUrls = (text: string): [number, number][] => {
  const spans: [number, number][] = [];
  for (const match of text.matchAll(URL_PATTERN)) {
    const groups = match.groups ?? {};
    const path = trimPath(groups["path"] ?? "");
    if (!isUrlCandidate(groups["scheme"], (groups["tld"] ?? "").toLowerCase(), path)) {
      continue;
    }
    const start = match.index;
    const end =
      start +
      (groups["scheme"]?.length ?? 0) +
      (groups["host"]?.length ?? 0) +
      (groups["port"]?.length ?? 0) +
      path.length;
    spans.push([start, end]);
  }
  return spans;
};

const weightOf = (codePoint: number): number =>
  X_NARROW_RANGES.some(([first, last]) => codePoint >= first && codePoint <= last)
    ? X_NARROW_WEIGHT
    : X_DEFAULT_WEIGHT;

const isEmojiSequence = (cluster: string): boolean => {
  const points = Array.from(cluster);
  if (points.length < 2) {
    return false;
  }
  const first = points[0] ?? "";
  const last = points.at(-1) ?? "";
  if (last.codePointAt(0) === KEYCAP && KEYCAP_BASES.includes(first)) {
    return true;
  }
  return points.some((point) => REGIONAL_INDICATOR.test(point) || PICTOGRAPHIC.test(point));
};

const weighSegment = (segment: string): number => {
  let total = 0;
  for (const cluster of splitGraphemes(segment)) {
    if (isEmojiSequence(cluster)) {
      total += X_DEFAULT_WEIGHT;
    } else {
      for (const point of cluster) {
        total += weightOf(point.codePointAt(0) ?? 0);
      }
    }
  }
  return total;
};

export const countXWeighted = (text: string): number => {
  const normalized = text.normalize("NFC");
  let total = 0;
  let cursor = 0;
  for (const [start, end] of findUrls(normalized)) {
    total += weighSegment(normalized.slice(cursor, start)) + X_URL_LENGTH;
    cursor = end;
  }
  return total + weighSegment(normalized.slice(cursor));
};

export const countText = (method: CountingMethod, text: string): number => {
  switch (method) {
    case "characters":
      return countCharacters(text);
    case "utf16":
      return countUtf16Units(text);
    case "graphemes":
      return countGraphemes(text);
    case "bytes":
      return countUtf8Bytes(text);
    case "x_weighted":
      return countXWeighted(text);
  }
};

export const exceedsLimit = (method: CountingMethod, text: string, limit: number): boolean =>
  countText(method, text) > limit;

export const composedCaption = (
  kind: ContentKind,
  caption: string,
  hashtags: readonly string[],
): string => {
  if (kind === "article" || hashtags.length === 0) {
    return caption;
  }
  const tags = hashtags.map((tag) => `#${tag}`).join(" ");
  return caption === "" ? tags : `${caption}\n\n${tags}`;
};

export interface TruncatedText {
  kept: string;
  cut: string;
}

export const truncateToLimit = (
  method: CountingMethod,
  text: string,
  limit: number,
): TruncatedText => {
  if (!exceedsLimit(method, text, limit)) {
    return { kept: text, cut: "" };
  }
  const clusters = splitGraphemes(text);
  let low = 0;
  let high = clusters.length;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (exceedsLimit(method, clusters.slice(0, middle).join(""), limit)) {
      high = middle - 1;
    } else {
      low = middle;
    }
  }
  const kept = clusters.slice(0, low).join("");
  return { kept, cut: text.slice(kept.length) };
};
