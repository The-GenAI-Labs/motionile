import { describe, expect, it } from "vitest";

import { generationErrorMessage, pinnedSkillsFailure } from "@/features/generation/errors";
import { emptyFormatFieldsDraft } from "@/features/generation/schemas/format-fields.schema";
import {
  buildCreateRequest,
  buildEstimateRequest,
  buildFeedbackRequest,
  canShowSourcesCard,
  createJobFormSchema,
  feedbackFormSchema,
} from "@/features/generation/schemas/generation.schema";
import {
  hasUsedContext,
  hostOf,
  partitionUsedSources,
  safeHref,
  uniqueCitedSources,
  usedSourceLabel,
  webSearchSummary,
} from "@/features/generation/schemas/job-context.schema";
import { ApiError } from "@/lib/api/api-error";

import { job as plainJob, jobDetail } from "./generation-fixtures";

const SKILL = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8091";
const SOURCE = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dd001";

const form = (overrides: Record<string, unknown> = {}) =>
  createJobFormSchema.parse({
    topicId: null,
    topicTitle: null,
    query: "How does DNS work?",
    durationSeconds: 60,
    aspects: ["16:9"],
    style: "minimal-dark",
    voiceId: null,
    language: "en",
    reviewStoryboard: false,
    subtitles: true,
    burnInSubtitles: false,
    sourceIds: [],
    webSearch: "auto",
    pinnedSkills: [],
    showSourcesCard: false,
    videoType: "educational-explainer",
    fieldsKind: "none",
    formatFields: emptyFormatFieldsDraft(),
    brand: "default",
    media: "auto",
    ...overrides,
  });

describe("create request with context options", () => {
  it("sends sources, the web search mode and pinned skill ids", () => {
    const request = buildCreateRequest(
      form({
        sourceIds: [SOURCE],
        webSearch: "on",
        pinnedSkills: [{ id: SKILL, slug: "kinetic-explainer", layer: "visual" }],
        showSourcesCard: true,
      }),
    );
    expect(request.options).toMatchObject({
      sourceIds: [SOURCE],
      webSearch: "on",
      pinnedSkillIds: [SKILL],
      showSourcesCard: true,
      style: "minimal-dark",
    });
  });

  it("uses the pinned style skill as the style", () => {
    const request = buildCreateRequest(
      form({ pinnedSkills: [{ id: SKILL, slug: "sunrise", layer: "style" }] }),
    );
    expect(request.options.style).toBe("sunrise");
  });

  it("drops the sources card when nothing can be cited", () => {
    expect(canShowSourcesCard({ sourceIds: [], webSearch: "off" })).toBe(false);
    expect(canShowSourcesCard({ sourceIds: [SOURCE], webSearch: "off" })).toBe(true);
    expect(canShowSourcesCard({ sourceIds: [], webSearch: "auto" })).toBe(true);
    const request = buildCreateRequest(form({ webSearch: "off", showSourcesCard: true }));
    expect(request.options.showSourcesCard).toBe(false);
  });

  it("limits sources to ten and pinned skills to six", () => {
    const ids = Array.from(
      { length: 11 },
      (_, index) => `${SOURCE.slice(0, -2)}${String(index).padStart(2, "0")}`,
    );
    expect(createJobFormSchema.safeParse({ ...form(), sourceIds: ids }).success).toBe(false);
    const pins = Array.from({ length: 7 }, () => ({ id: SKILL, slug: "x", layer: "visual" }));
    expect(createJobFormSchema.safeParse({ ...form(), pinnedSkills: pins }).success).toBe(false);
  });

  it("sends the web search mode with the estimate", () => {
    const request = buildEstimateRequest({
      durationSeconds: 30,
      aspects: ["16:9"],
      voiceId: null,
      webSearch: "off",
    });
    expect(request.options.webSearch).toBe("off");
  });
});

describe("pinned skill refusals", () => {
  const refusal = (reason: string, skillId?: string) =>
    new ApiError({
      kind: "http",
      status: 422,
      code: "pinned_skills_unfit",
      title: "Pinned skills do not fit",
      detail: null,
      extensions: skillId === undefined ? { reason } : { reason, skillId },
    });

  it.each([
    ["pin_not_found", "no longer exists"],
    ["pin_disabled", "turned off"],
    ["pin_not_ready", "safety scan"],
    ["pin_duplicate", "more than once"],
    ["pin_system_style", "style option"],
    ["pin_style_limit", "one style"],
    ["pin_visual_limit", "three visual"],
    ["pin_domain_limit", "two domain"],
    ["pin_token_budget", "too long"],
    ["pin_style_conflict", "differs"],
    ["preview_needs_own_skill", "your own skills"],
  ])("maps %s to guidance", (reason, fragment) => {
    expect(generationErrorMessage(refusal(reason))).toContain(fragment);
  });

  it("falls back for an unknown reason and exposes the skill", () => {
    expect(generationErrorMessage(refusal("something_new"))).toContain("cannot be used");
    expect(pinnedSkillsFailure(refusal("pin_disabled", SKILL))).toEqual({
      reason: "pin_disabled",
      skillId: SKILL,
    });
    expect(pinnedSkillsFailure(new Error("x"))).toBeNull();
  });
});

describe("feedback form", () => {
  it("requires a rating from 1 to 5, at most eight tags and a short comment", () => {
    expect(feedbackFormSchema.safeParse({ rating: 0, tags: [], comment: "" }).success).toBe(false);
    expect(feedbackFormSchema.safeParse({ rating: 6, tags: [], comment: "" }).success).toBe(false);
    expect(feedbackFormSchema.safeParse({ rating: 3, tags: ["bogus"], comment: "" }).success).toBe(
      false,
    );
    expect(
      feedbackFormSchema.safeParse({ rating: 3, tags: [], comment: "x".repeat(1001) }).success,
    ).toBe(false);
    expect(
      feedbackFormSchema.safeParse({ rating: 3, tags: ["clear"], comment: "x".repeat(1000) })
        .success,
    ).toBe(true);
  });

  it("trims the comment and sends null for an empty one", () => {
    expect(buildFeedbackRequest({ rating: 4, tags: ["clear"], comment: "  Nice  " })).toEqual({
      rating: 4,
      tags: ["clear"],
      comment: "Nice",
    });
    expect(buildFeedbackRequest({ rating: 4, tags: [], comment: "   " }).comment).toBeNull();
  });
});

describe("job context helpers", () => {
  it("only links to http and https addresses", () => {
    expect(safeHref("https://example.com/a")).toBe("https://example.com/a");
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,x")).toBeNull();
    expect(safeHref("not a url")).toBeNull();
    expect(safeHref(null)).toBeNull();
    expect(hostOf("https://www.example.org/x")).toBe("example.org");
    expect(hostOf(null)).toBeNull();
  });

  it("labels sources and splits library sources from web pages", () => {
    const web = {
      kind: "web",
      sourceId: null,
      title: "",
      uri: "https://www.example.org/x",
    } as const;
    const doc = { kind: "document", sourceId: SOURCE, title: "Notes", uri: null } as const;
    expect(usedSourceLabel(web)).toBe("example.org");
    expect(usedSourceLabel({ ...web, uri: null })).toBe("Untitled source");
    expect(usedSourceLabel(doc)).toBe("Notes");
    expect(partitionUsedSources([web, doc])).toEqual({ library: [doc], web: [web] });
  });

  it("collects each cited source once with its scenes", () => {
    const citation = (chunkId: string, title: string) => ({
      chunkId,
      sourceTitle: title,
      sourceUri: `https://example.com/${title}`,
      heading: null,
      excerpt: "x",
    });
    const job = jobDetail({
      citations: [
        { sceneId: "s1", citations: [citation("a", "one"), citation("b", "two")] },
        { sceneId: "s2", citations: [citation("c", "one")] },
      ],
    });
    expect(uniqueCitedSources(job)).toEqual([
      { title: "one", uri: "https://example.com/one", sceneIds: ["s1", "s2"] },
      { title: "two", uri: "https://example.com/two", sceneIds: ["s1"] },
    ]);
    expect(uniqueCitedSources(plainJob())).toEqual([]);
  });

  it("knows when a video used anything and describes the web search", () => {
    expect(hasUsedContext(jobDetail())).toBe(false);
    expect(hasUsedContext(jobDetail({ webSearch: { mode: "on", searched: true, pages: 2 } }))).toBe(
      true,
    );
    expect(
      webSearchSummary(jobDetail({ webSearch: { mode: "on", searched: true, pages: 2 } })),
    ).toBe("Web search ran and found 2 pages.");
    expect(
      webSearchSummary(jobDetail({ webSearch: { mode: "auto", searched: false, pages: 0 } })),
    ).toBe("Web search did not run for this video.");
    expect(webSearchSummary(plainJob())).toBeNull();
  });
});
