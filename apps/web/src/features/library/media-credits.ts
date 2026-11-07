import { isHttpsUrl } from "@/features/library/schemas/library.schema";
import type {
  AttributionLink,
  JobMedia,
  SceneMedia,
  SceneMediaCredit,
} from "@/features/library/types/library.types";

export interface CreditLink {
  text: string;
  href: string | null;
}

export interface StockCredit {
  key: string;
  attribution: string;
  author: CreditLink | null;
  page: CreditLink | null;
  license: CreditLink | null;
}

export interface MediaCredits {
  stock: StockCredit[];
  generatedImages: number;
  generatedClips: number;
  uploads: number;
  providerLinks: AttributionLink[];
}

const providerNames: Readonly<Record<string, string>> = {
  pexels: "Pexels",
  pixabay: "Pixabay",
};

export const providerName = (provider: string | null | undefined): string | null =>
  provider === null || provider === undefined ? null : (providerNames[provider] ?? provider);

const safeLink = (text: string | null | undefined, url: string | null | undefined) => {
  if (text === null || text === undefined || text.trim() === "") {
    return null;
  }
  return {
    text: text.trim(),
    href: url !== null && url !== undefined && isHttpsUrl(url) ? url : null,
  };
};

const stockAttribution = (credit: SceneMediaCredit): string => {
  const provider = providerName(credit.provider);
  if (
    credit.attribution !== null &&
    credit.attribution !== undefined &&
    credit.attribution !== ""
  ) {
    return credit.attribution;
  }
  return provider === null ? "Licensed stock media" : `Licensed stock media from ${provider}`;
};

const isReady = (item: SceneMedia): boolean => item.status === "ready";

const stockKey = (credit: SceneMediaCredit, item: SceneMedia): string =>
  [credit.provider ?? "", credit.pageUrl ?? credit.attribution ?? item.id].join("|");

export const mediaCreditsFrom = (media: JobMedia): MediaCredits => {
  const ready = media.items.filter(isReady);
  const stock = new Map<string, StockCredit>();
  for (const item of ready) {
    const credit = item.credit;
    if (credit?.source !== "stock") {
      continue;
    }
    const key = stockKey(credit, item);
    if (!stock.has(key)) {
      const provider = providerName(credit.provider);
      const page = safeLink(
        provider === null ? "Source page" : `View on ${provider}`,
        credit.pageUrl,
      );
      stock.set(key, {
        key,
        attribution: stockAttribution(credit),
        author: safeLink(credit.authorName, credit.authorUrl),
        page: page?.href === null ? null : page,
        license: safeLink(credit.licenseName, credit.licenseUrl),
      });
    }
  }
  const generated = ready.filter((item) => item.source === "generated");
  return {
    stock: [...stock.values()],
    generatedImages: generated.filter((item) => item.kind !== "sequence").length,
    generatedClips: generated.filter((item) => item.kind === "sequence").length,
    uploads: ready.filter((item) => item.source === "user_upload").length,
    providerLinks: media.attributionLinks.filter((link) => isHttpsUrl(link.url)),
  };
};

export const hasMediaCredits = (credits: MediaCredits): boolean =>
  credits.stock.length > 0 ||
  credits.generatedImages > 0 ||
  credits.generatedClips > 0 ||
  credits.uploads > 0;

export const countLabel = (count: number, one: string, many: string): string =>
  `${String(count)} ${count === 1 ? one : many}`;
