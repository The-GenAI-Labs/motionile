import type {
  CachedJob,
  CitedSource,
  UsedSource,
} from "@/features/generation/types/generation.types";

export const safeHref = (uri: string | null | undefined): string | null => {
  if (uri === null || uri === undefined) {
    return null;
  }
  try {
    const parsed = new URL(uri);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
};

export const hostOf = (uri: string | null | undefined): string | null => {
  const href = safeHref(uri);
  return href === null ? null : new URL(href).hostname.replace(/^www\./, "");
};

export const usedSourceLabel = (source: UsedSource): string =>
  source.title.trim() === "" ? (hostOf(source.uri) ?? "Untitled source") : source.title;

export const isSourceRemoved = (source: UsedSource): boolean => source.sourceId === null;

export const sourceKindLabels = {
  url: "Web page you added",
  document: "Document",
  web: "Web search",
} as const satisfies Record<UsedSource["kind"], string>;

export const partitionUsedSources = (
  sources: readonly UsedSource[],
): { library: UsedSource[]; web: UsedSource[] } => ({
  library: sources.filter((source) => source.kind !== "web"),
  web: sources.filter((source) => source.kind === "web"),
});

export const uniqueCitedSources = (job: CachedJob): CitedSource[] => {
  const seen = new Map<string, CitedSource>();
  for (const scene of job.citations ?? []) {
    for (const citation of scene.citations) {
      const key = `${citation.sourceTitle}|${citation.sourceUri ?? ""}`;
      const existing = seen.get(key);
      if (existing === undefined) {
        seen.set(key, {
          title: citation.sourceTitle,
          uri: citation.sourceUri,
          sceneIds: [scene.sceneId],
        });
      } else if (!existing.sceneIds.includes(scene.sceneId)) {
        existing.sceneIds.push(scene.sceneId);
      }
    }
  }
  return [...seen.values()];
};

export const webSearchSummary = (job: CachedJob): string | null => {
  const search = job.webSearch;
  if (search === undefined) {
    return null;
  }
  if (search.searched) {
    return `Web search ran and found ${String(search.pages)} ${search.pages === 1 ? "page" : "pages"}.`;
  }
  return search.mode === "off" ? "Web search was off." : "Web search did not run for this video.";
};

export const hasUsedContext = (job: CachedJob): boolean =>
  (job.usedMemories?.length ?? 0) > 0 ||
  (job.usedSources?.length ?? 0) > 0 ||
  (job.usedSkills?.length ?? 0) > 0 ||
  job.webSearch?.searched === true;
