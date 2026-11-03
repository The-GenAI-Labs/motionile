import { describe, expect, it } from "vitest";

import { rulesFor } from "@/features/publish-composer/rules";
import {
  buildCreateRequest,
  buildSettings,
  buildUpdateRequest,
  composerFormSchema,
  defaultTarget,
  emptyComposerValues,
  requestFingerprint,
  scheduledInstant,
  settingProblems,
} from "@/features/publish-composer/schemas/composer.schema";
import type {
  ComposerFormValues,
  TargetFormValues,
} from "@/features/publish-composer/types/composer.types";

import {
  accountIds,
  devtoAccount,
  tiktokAccount,
  xAccount,
  youtubeAccount,
} from "./publish-composer-fixtures";

const defaults = {
  title: "Hash maps",
  masterCaption: "Shared",
  availableAspects: ["9:16", "16:9"] as const,
};

const withTargets = (...targets: TargetFormValues[]): ComposerFormValues => ({
  ...emptyComposerValues(),
  targets,
});

const youtube = (overrides: Partial<TargetFormValues> = {}): TargetFormValues => {
  const base = defaultTarget(youtubeAccount, defaults);
  return {
    ...base,
    settings: { ...base.settings, made_for_kids: false },
    ...overrides,
  };
};

describe("default targets", () => {
  it("starts video targets with the master caption and the first accepted aspect that exists", () => {
    const tiktok = defaultTarget(tiktokAccount, defaults);
    const x = defaultTarget(xAccount, defaults);

    expect(tiktok).toMatchObject({ aspect: "9:16", caption: "Shared", platform: "tiktok" });
    expect(x.aspect).toBe("16:9");
  });

  it("starts blog targets without a caption, an article or a long title", () => {
    const blog = defaultTarget(devtoAccount, {
      ...defaults,
      title: "t".repeat(300),
    });

    expect(blog.caption).toBe("");
    expect(blog.article).toBeNull();
    expect(blog.title).toHaveLength(rulesFor("devto").titleMax ?? 0);
    expect(blog.aspect).toBe("16:9");
  });

  it("gives TikTok no privacy default and YouTube no made-for-kids default", () => {
    expect(defaultTarget(tiktokAccount, defaults).settings["privacy_level"]).toBe("");
    expect(defaultTarget(youtubeAccount, defaults).settings["made_for_kids"]).toBeNull();
  });
});

describe("platform setting problems", () => {
  it("requires the YouTube privacy, made-for-kids answer and category", () => {
    expect(
      settingProblems("youtube", { privacy_status: "", made_for_kids: null, category_id: "" }).map(
        (problem) => problem.key,
      ),
    ).toEqual(["privacy_status", "made_for_kids", "category_id"]);
    expect(
      settingProblems("youtube", {
        privacy_status: "public",
        made_for_kids: false,
        category_id: "27",
      }),
    ).toEqual([]);
  });

  it("requires a TikTok privacy choice and a disclosure choice when disclosing", () => {
    expect(settingProblems("tiktok", { privacy_level: "" }).map((problem) => problem.key)).toEqual([
      "privacy_level",
    ]);
    expect(
      settingProblems("tiktok", {
        privacy_level: "PUBLIC_TO_EVERYONE",
        ui_commercial_disclosure: true,
        brand_content_toggle: false,
        brand_organic_toggle: false,
      }).map((problem) => problem.key),
    ).toEqual(["brand_content_toggle"]);
  });

  it("refuses private branded TikTok content", () => {
    expect(
      settingProblems("tiktok", {
        privacy_level: "SELF_ONLY",
        ui_commercial_disclosure: true,
        brand_content_toggle: true,
        brand_organic_toggle: false,
      }).map((problem) => problem.message),
    ).toEqual(["Branded content cannot be private. Choose another privacy option."]);
  });

  it("requires LinkedIn visibility and blog status, and an https canonical address", () => {
    expect(settingProblems("linkedin", {}).map((problem) => problem.key)).toEqual(["visibility"]);
    expect(settingProblems("ghost", { status: "" }).map((problem) => problem.key)).toEqual([
      "status",
    ]);
    expect(
      settingProblems("devto", {
        status: "draft",
        ui_canonical_mode: "custom",
        canonicalUrl: "http://example.com",
      }).map((problem) => problem.key),
    ).toEqual(["canonicalUrl"]);
  });
});

describe("settings sent to the server", () => {
  it("drops interface-only keys and nulls", () => {
    expect(
      buildSettings("youtube", {
        privacy_status: "private",
        made_for_kids: false,
        category_id: "27",
        tags: ["a"],
        extra: null,
        ui_something: "x",
      }),
    ).toEqual({ privacy_status: "private", made_for_kids: false, category_id: "27", tags: ["a"] });
  });

  it("turns the Instagram cover seconds into milliseconds", () => {
    expect(buildSettings("instagram", { share_to_feed: true, ui_cover_seconds: "1.5" })).toEqual({
      share_to_feed: true,
      thumb_offset_ms: 1500,
    });
    expect(buildSettings("instagram", { share_to_feed: true, ui_cover_seconds: "" })).toEqual({
      share_to_feed: true,
    });
  });

  it("clears the TikTok brand toggles unless the disclosure is on", () => {
    expect(
      buildSettings("tiktok", {
        privacy_level: "SELF_ONLY",
        brand_content_toggle: true,
        brand_organic_toggle: true,
        ui_commercial_disclosure: false,
      }),
    ).toEqual({
      privacy_level: "SELF_ONLY",
      brand_content_toggle: false,
      brand_organic_toggle: false,
    });
  });

  it("maps the blog canonical choice to the server settings", () => {
    const base = { status: "draft", embedVideo: true, canonicalUrl: "https://example.com/a" };

    expect(buildSettings("devto", { ...base, ui_canonical_mode: "none" })).toEqual({
      status: "draft",
      embedVideo: true,
    });
    expect(buildSettings("devto", { ...base, ui_canonical_mode: "share" })).toEqual({
      status: "draft",
      embedVideo: true,
      canonicalToShare: true,
    });
    expect(buildSettings("devto", { ...base, ui_canonical_mode: "custom" })).toEqual({
      status: "draft",
      embedVideo: true,
      canonicalUrl: "https://example.com/a",
    });
  });
});

describe("request building", () => {
  const context = { jobId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001", timezone: "Asia/Kolkata" };

  it("builds the create and update bodies with the schedule in UTC", () => {
    const values: ComposerFormValues = {
      ...withTargets(youtube({ caption: "  Words  ", hashtags: ["maps"] })),
      masterCaption: " Master ",
      scheduleMode: "later",
      scheduledLocal: "2099-01-01T10:00",
    };
    const instant = new Date("2099-01-01T10:00").toISOString();

    expect(buildCreateRequest(values, context)).toEqual({
      jobId: context.jobId,
      masterCaption: "Master",
      scheduledAt: instant,
      timezone: "Asia/Kolkata",
      targets: [
        {
          accountId: accountIds.youtube,
          aspect: "16:9",
          title: "Hash maps",
          caption: "Words",
          hashtags: ["maps"],
          settings: expect.objectContaining({ made_for_kids: false }) as Record<string, unknown>,
        },
      ],
    });
    expect(buildUpdateRequest(values, context)).toMatchObject({
      masterCaption: "Master",
      scheduledAt: instant,
      timezone: "Asia/Kolkata",
    });
  });

  it("ignores a stale schedule when publishing now", () => {
    const values = { ...withTargets(youtube()), scheduledLocal: "2099-01-01T10:00" };

    expect(buildCreateRequest(values, context).scheduledAt).toBeNull();
  });

  it("changes the fingerprint when any sent value changes", () => {
    const values = withTargets(youtube());

    expect(requestFingerprint(values, context)).toBe(requestFingerprint(values, context));
    expect(requestFingerprint(withTargets(youtube({ caption: "x" })), context)).not.toBe(
      requestFingerprint(values, context),
    );
    expect(requestFingerprint(values, { ...context, timezone: "UTC" })).not.toBe(
      requestFingerprint(values, context),
    );
  });

  it("reads local date and time input as an instant", () => {
    expect(scheduledInstant("")).toBeNull();
    expect(scheduledInstant("not a date")).toBeNull();
    expect(scheduledInstant("2099-01-01T10:00")).toBe(new Date("2099-01-01T10:00").toISOString());
  });
});

describe("form schema", () => {
  const issues = (values: ComposerFormValues) => {
    const result = composerFormSchema.safeParse(values);
    return result.success ? [] : result.error.issues.map((issue) => issue.path.join("."));
  };

  it("needs at least one account", () => {
    expect(issues(emptyComposerValues())).toEqual(["targets"]);
  });

  it("accepts a valid YouTube target", () => {
    expect(issues(withTargets(youtube({ caption: "Fine" })))).toEqual([]);
  });

  it("counts hashtags toward the caption limit with each platform's method", () => {
    const x = {
      ...defaultTarget(xAccount, defaults),
      caption: "a".repeat(275),
      hashtags: ["tides"],
    };

    expect(issues(withTargets(x))).toEqual(["targets.0.caption"]);
  });

  it("requires a title where the platform has one and limits hashtags", () => {
    const untitled = youtube({ title: "  " });
    const crowded = {
      ...defaultTarget(devtoAccount, defaults),
      hashtags: ["a", "b", "c", "d", "e"],
    };

    expect(issues(withTargets(untitled))).toContain("targets.0.title");
    expect(issues(withTargets(crowded))).toEqual(
      expect.arrayContaining(["targets.0.hashtags", "targets.0.article"]),
    );
  });

  it("checks a scheduled time", () => {
    const base = withTargets(youtube());

    expect(issues({ ...base, scheduleMode: "later", scheduledLocal: "" })).toEqual([
      "scheduledLocal",
    ]);
    expect(issues({ ...base, scheduleMode: "later", scheduledLocal: "2020-01-01T10:00" })).toEqual([
      "scheduledLocal",
    ]);
    expect(issues({ ...base, scheduleMode: "later", scheduledLocal: "2099-01-01T10:00" })).toEqual(
      [],
    );
  });

  it("allows at most twenty accounts", () => {
    const many = Array.from({ length: 21 }, () => youtube());

    expect(issues(withTargets(...many))).toContain("targets");
  });
});
