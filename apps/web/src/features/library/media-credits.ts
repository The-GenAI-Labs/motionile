import { isHttpsUrl } from "@/features/library/schemas/library.schema";
import type {
  AttributionLink,
  JobMedia,
  MediaCredit,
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
  other: string[];
  providerLinks: AttributionLink[];
}

const providerNames: Readonly<Record<string, string>> = {
  pexels: "Pexels",
  pixabay: "Pixabay",
  openai: "OpenAI",
  bfl: "Black Forest Labs",
  gemini: "Google Gemini",
};

export const stockAttributionLinks = {
  pixabay: {
    provider: "pixabay",
    text: "Images and videos from Pixabay",
    url: "https://pixabay.com/",
  },
  pexels: { provider: "pexels", text: "Photos provided by Pexels", url: "https://www.pexels.com" },
} as const satisfies Record<AttributionLink["provider"], AttributionLink>;

const isStockProvider = (provider: string): provider is AttributionLink["provider"] =>
  provider in stockAttributionLinks;

export const providerName = (provider: string | null | undefined): string | null =>
  provider === null || provider === undefined ? null : (providerNames[provider] ?? provider);

export const countLabel = (count: number, one: string, many: string): string =>
  `${String(count)} ${count === 1 ? one : many}`;

const safeLink = (text: string | null | undefined, url: string | null | undefined) => {
  if (text === null || text === undefined || text.trim() === "") {
    return null;
  }
  return {
    text: text.trim(),
    href: url !== null && url !== undefined && isHttpsUrl(url) ? url : null,
  };
};

const pageLink = (provider: string | null | undefined, url: string | null | undefined) => {
  const name = providerName(provider);
  const page = safeLink(name === null ? "Source page" : `View on ${name}`, url);
  return page?.href === null ? null : page;
};

const fallbackAttribution = (provider: string | null | undefined): string => {
  const name = providerName(provider);
  return name === null ? "Licensed stock media" : `Licensed stock media from ${name}`;
};

const linksFor = (providers: readonly string[]): AttributionLink[] =>
  [...new Set(providers)].filter(isStockProvider).map((name) => stockAttributionLinks[name]);

const stockKey = (credit: SceneMediaCredit, item: SceneMedia): string =>
  [credit.provider ?? "", credit.pageUrl ?? credit.attribution ?? item.id].join("|");

export const mediaCreditsFrom = (media: JobMedia): MediaCredits => {
  const ready = media.items.filter((item) => item.status === "ready");
  const stock = new Map<string, StockCredit>();
  for (const item of ready) {
    const credit = item.credit;
    if (credit?.source !== "stock") {
      continue;
    }
    const key = stockKey(credit, item);
    if (!stock.has(key)) {
      stock.set(key, {
        key,
        attribution:
          credit.attribution === null ||
          credit.attribution === undefined ||
          credit.attribution === ""
            ? fallbackAttribution(credit.provider)
            : credit.attribution,
        author: safeLink(credit.authorName, credit.authorUrl),
        page: pageLink(credit.provider, credit.pageUrl),
        license: safeLink(credit.licenseName, credit.licenseUrl),
      });
    }
  }
  const generated = ready.filter((item) => item.source === "generated");
  const images = generated.filter((item) => item.kind !== "sequence").length;
  const clips = generated.length - images;
  const uploads = ready.filter((item) => item.source === "user_upload").length;
  return {
    stock: [...stock.values()],
    other: [
      images > 0 ? `${countLabel(images, "image", "images")} generated with AI` : null,
      clips > 0 ? `${countLabel(clips, "video clip", "video clips")} generated with AI` : null,
      uploads > 0 ? `${countLabel(uploads, "image", "images")} you uploaded` : null,
    ].filter((line) => line !== null),
    providerLinks: media.attributionLinks.filter((link) => isHttpsUrl(link.url)),
  };
};

const listKey = (credit: MediaCredit, index: number): string =>
  [credit.provider, credit.pageUrl ?? String(index)].join("|");

export const mediaCreditsFromList = (credits: readonly MediaCredit[]): MediaCredits => {
  const stock = credits.filter((credit) => !credit.generated);
  const generated = [
    ...new Set(credits.filter((credit) => credit.generated).map((credit) => credit.provider)),
  ];
  return {
    stock: stock.map((credit, index) => ({
      key: listKey(credit, index),
      attribution: fallbackAttribution(credit.provider),
      author: safeLink(credit.authorName, credit.authorUrl),
      page: pageLink(credit.provider, credit.pageUrl),
      license: safeLink(credit.licenseName, credit.licenseUrl),
    })),
    other: generated.map(
      (provider) => `Images or clips generated with AI by ${providerName(provider) ?? provider}`,
    ),
    providerLinks: linksFor(stock.map((credit) => credit.provider)),
  };
};

export const hasMediaCredits = (credits: MediaCredits): boolean =>
  credits.stock.length > 0 || credits.other.length > 0;
