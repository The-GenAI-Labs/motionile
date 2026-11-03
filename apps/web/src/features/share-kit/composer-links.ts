import { countXWeighted } from "@/features/publish-composer/counting";
import { X_MAX_WEIGHTED_LENGTH } from "@/features/publish-composer/counting-tables";

export type ComposerLinkId = "x" | "threads" | "linkedin" | "facebook";

export interface ComposerLink {
  id: ComposerLinkId;
  label: string;
  href: string | null;
  note: string | null;
}

export const MEDIUM_IMPORT_URL = "https://medium.com/p/import";

const encode = (value: string): string => encodeURIComponent(value);

const query = (pairs: readonly (readonly [string, string | null])[]): string =>
  pairs
    .filter((pair): pair is readonly [string, string] => pair[1] !== null && pair[1] !== "")
    .map(([key, value]) => `${key}=${encode(value)}`)
    .join("&");

export const xIntentUrl = (text: string, shareUrl: string | null): string =>
  `https://x.com/intent/tweet?${query([
    ["text", text],
    ["url", shareUrl],
  ])}`;

export const threadsIntentUrl = (text: string, shareUrl: string | null): string =>
  `https://www.threads.com/intent/post?${query([
    ["text", text],
    ["url", shareUrl],
  ])}`;

export const linkedinShareUrl = (shareUrl: string): string =>
  `https://www.linkedin.com/sharing/share-offsite/?${query([["url", shareUrl]])}`;

export const facebookShareUrl = (shareUrl: string): string =>
  `https://www.facebook.com/sharer/sharer.php?${query([["u", shareUrl]])}`;

const NEEDS_PAGE = "Create the share page first. This composer shares a link, not text.";

export const xLengthNote = (text: string, shareUrl: string | null): string | null => {
  const joined = shareUrl === null ? text : `${text} ${shareUrl}`;
  const used = countXWeighted(joined);
  return used > X_MAX_WEIGHTED_LENGTH
    ? `The text and link count ${String(used)} of ${String(X_MAX_WEIGHTED_LENGTH)}. Shorten the caption before you post.`
    : null;
};

export const composerLinks = (text: string, shareUrl: string | null): ComposerLink[] => [
  {
    id: "x",
    label: "X",
    href: xIntentUrl(text, shareUrl),
    note: xLengthNote(text, shareUrl),
  },
  {
    id: "threads",
    label: "Threads",
    href: threadsIntentUrl(text, shareUrl),
    note: null,
  },
  {
    id: "linkedin",
    label: "LinkedIn",
    href: shareUrl === null ? null : linkedinShareUrl(shareUrl),
    note: shareUrl === null ? NEEDS_PAGE : "LinkedIn builds the preview from the share page.",
  },
  {
    id: "facebook",
    label: "Facebook",
    href: shareUrl === null ? null : facebookShareUrl(shareUrl),
    note: shareUrl === null ? NEEDS_PAGE : "Facebook builds the preview from the share page.",
  },
];
