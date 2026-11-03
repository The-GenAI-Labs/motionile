import { describe, expect, it } from "vitest";

import {
  buildSpecUpdate,
  canReprocess,
  formatAverageTime,
  formatSuccessRate,
  specFormSchema,
  specFormValues,
  verifiedOnOf,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import {
  applyPublicationEvent,
  canCancelPublication,
  chipStatus,
  formatInZone,
  isPostLink,
  isPublicationSettled,
  parsePublicationEvent,
  parsePublicationSnapshot,
  resolveFormSchema,
  stageLabel,
  warningMessage,
} from "@/features/publishing/schemas/publication.schema";

import {
  DEVTO_TARGET_ID,
  monitoredTarget,
  publication,
  PUBLICATION_ID,
  spec,
  summary,
  target,
  YOUTUBE_TARGET_ID,
} from "./publication-fixtures";

const eventJson = (overrides: Record<string, unknown> = {}) =>
  JSON.stringify({
    type: "target.published",
    publicationId: PUBLICATION_ID,
    publicationStatus: "publishing",
    at: "2026-11-03T10:05:00+00:00",
    targetId: YOUTUBE_TARGET_ID,
    targetStatus: "published",
    platform: "youtube",
    detail: {},
    ...overrides,
  });

describe("settled publications", () => {
  it("treats a cancelled publication as settled", () => {
    expect(isPublicationSettled(publication({ status: "cancelled", targets: [] }))).toBe(true);
  });

  it("waits while a target is still in flight or the status is not final", () => {
    expect(isPublicationSettled(publication({ status: "publishing" }))).toBe(false);
    expect(
      isPublicationSettled(
        publication({ status: "completed", summary: summary({ total: 1, inFlight: 1 }) }),
      ),
    ).toBe(false);
  });

  it("waits for the automatic status checks of an unknown target", () => {
    const checking = publication({
      status: "partially_failed",
      targets: [target({ status: "unknown", reconcileAttempts: 1 })],
    });
    const exhausted = publication({
      status: "partially_failed",
      targets: [target({ status: "unknown", reconcileAttempts: 2 })],
    });

    expect(isPublicationSettled(checking)).toBe(false);
    expect(isPublicationSettled(exhausted)).toBe(true);
  });
});

describe("stream messages", () => {
  it("parses an event with an offset timestamp and drops unknown target statuses", () => {
    expect(parsePublicationEvent(eventJson())).toMatchObject({
      type: "target.published",
      targetStatus: "published",
      publicationStatus: "publishing",
    });
    expect(parsePublicationEvent(eventJson({ targetStatus: "exploded" }))?.targetStatus).toBeNull();
  });

  it("rejects malformed events and snapshots", () => {
    expect(parsePublicationEvent("not json")).toBeNull();
    expect(parsePublicationEvent(eventJson({ publicationId: "nope" }))).toBeNull();
    expect(parsePublicationSnapshot("{}")).toBeNull();
    expect(parsePublicationSnapshot(JSON.stringify(publication()))).toMatchObject({
      id: PUBLICATION_ID,
    });
  });

  it("applies a change to the matching target and the publication status", () => {
    const current = publication({
      status: "publishing",
      targets: [
        target({ status: "uploading", externalUrl: null }),
        target({ id: DEVTO_TARGET_ID, platform: "devto", status: "pending" }),
      ],
    });
    const event = parsePublicationEvent(eventJson({ publicationStatus: "completed" }));
    if (event === null) {
      throw new Error("The event did not parse.");
    }

    const next = applyPublicationEvent(current, event);

    expect(next.status).toBe("completed");
    expect(next.targets.map((item) => item.status)).toEqual(["published", "pending"]);
  });

  it("records the retry time of a rescheduled target", () => {
    const event = parsePublicationEvent(
      eventJson({
        type: "target.retry_scheduled",
        targetStatus: "pending",
        detail: { retryAt: "2026-11-03T10:30:00+00:00" },
      }),
    );
    if (event === null) {
      throw new Error("The event did not parse.");
    }

    const next = applyPublicationEvent(publication({ targets: [target()] }), event);

    expect(next.targets[0]?.nextAttemptAt).toBe("2026-11-03T10:30:00+00:00");
  });
});

describe("target chips", () => {
  const youtube = target({ status: "uploading" });
  const blog = target({
    id: DEVTO_TARGET_ID,
    platform: "devto",
    status: "pending",
    dependsOn: [YOUTUBE_TARGET_ID],
  });

  it("shows a pending target as waiting while its dependency is in flight", () => {
    expect(chipStatus(blog, [youtube, blog])).toBe("waiting");
  });

  it("shows it as pending once the dependency finished", () => {
    expect(chipStatus(blog, [target({ status: "published" }), blog])).toBe("pending");
    expect(chipStatus(blog, [target({ status: "failed" }), blog])).toBe("pending");
  });

  it("keeps every other status as it is", () => {
    expect(chipStatus(target({ status: "unknown" }), [])).toBe("unknown");
  });
});

describe("friendly text", () => {
  it("maps known warning codes and describes unknown ones", () => {
    expect(warningMessage("thumbnail_not_permitted")).toMatch(/verified channels/);
    expect(warningMessage("captions_failed")).toMatch(/captions could not be uploaded/);
    expect(warningMessage("privacy_forced_private")).toMatch(/published as private/);
    expect(warningMessage("brand_new_code")).toContain("brand_new_code");
  });

  it("labels the known stages and ignores the others", () => {
    expect(stageLabel("uploading")).toBe("Uploading the video");
    expect(stageLabel("mystery")).toBeNull();
    expect(stageLabel(null)).toBeNull();
  });

  it("formats a schedule in the stored time zone", () => {
    expect(formatInZone("2026-11-06T10:00:00.000Z", "Asia/Kolkata")).toContain("3:30");
    expect(formatInZone("2026-11-06T10:00:00.000Z", "Asia/Kolkata")).toContain("(Asia/Kolkata)");
    expect(formatInZone("2026-11-06T10:00:00.000Z", "Not/AZone")).toContain("your local time");
  });

  it("allows cancelling only drafts and scheduled publications", () => {
    expect(canCancelPublication(publication({ status: "scheduled" }))).toBe(true);
    expect(canCancelPublication(publication({ status: "draft" }))).toBe(true);
    expect(canCancelPublication(publication({ status: "publishing" }))).toBe(false);
  });
});

describe("post link", () => {
  it("accepts public https links only", () => {
    expect(isPostLink("https://www.youtube.com/watch?v=abc")).toBe(true);
    expect(isPostLink("http://www.youtube.com/watch?v=abc")).toBe(false);
    expect(isPostLink("https://user:pw@example.com/post")).toBe(false);
    expect(isPostLink("javascript:alert(1)")).toBe(false);
  });

  it("validates the resolve form", () => {
    expect(resolveFormSchema.safeParse({ url: "  " }).success).toBe(false);
    expect(resolveFormSchema.safeParse({ url: "http://example.com/post/1" }).success).toBe(false);
    expect(resolveFormSchema.parse({ url: " https://example.com/post/1 " }).url).toBe(
      "https://example.com/post/1",
    );
  });
});

describe("admin helpers", () => {
  it("formats rates and times, with a placeholder when there is no data", () => {
    expect(formatSuccessRate(0.9375)).toBe("93.8%");
    expect(formatSuccessRate(null)).toBe("No data");
    expect(formatAverageTime(42)).toBe("42 s");
    expect(formatAverageTime(125)).toBe("2 min 5 s");
    expect(formatAverageTime(undefined)).toBe("No data");
  });

  it("offers reprocess for unknown targets and stuck ones in a running publication", () => {
    expect(canReprocess(monitoredTarget({ status: "unknown" }), "partially_failed")).toBe(true);
    expect(canReprocess(monitoredTarget({ status: "uploading" }), "publishing")).toBe(true);
    expect(canReprocess(monitoredTarget({ status: "uploading" }), "completed")).toBe(false);
    expect(canReprocess(monitoredTarget({ status: "failed" }), "publishing")).toBe(false);
  });
});

describe("specification form", () => {
  it("shows the stored values in friendly units", () => {
    const values = specFormValues(spec());

    expect(values.maxDurationSeconds).toBe("43200");
    expect(values.minDurationSeconds).toBe("1");
    expect(values.maxSizeMb).toBe("262144");
    expect(values.rateLimitPerDay).toBe("50");
    expect(values.accountLimitPerDay).toBe("");
    expect(values.verifiedOn).toBe("2026-11-02");
    expect(verifiedOnOf(spec())).toBe("2026-11-02");
  });

  it("sends nothing when nothing changed", () => {
    expect(buildSpecUpdate(spec(), specFormValues(spec()))).toBeNull();
  });

  it("sends only the changed values with the version it read", () => {
    const values = {
      ...specFormValues(spec()),
      captionMaxChars: "4000",
      maxDurationSeconds: "600",
      isEnabled: false,
      verifiedOn: "2026-11-03",
    };

    expect(buildSpecUpdate(spec(), values)).toEqual({
      version: 3,
      captionMaxChars: 4000,
      maxDurationMs: 600_000,
      isEnabled: false,
      metadata: {
        sourceUrls: ["https://developers.google.com/youtube/v3/docs/videos/insert"],
        verifiedOn: "2026-11-03",
      },
    });
  });

  it("rejects values that are not numbers or are out of order", () => {
    const base = specFormValues(spec());

    expect(specFormSchema.safeParse({ ...base, captionMaxChars: "abc" }).success).toBe(false);
    expect(specFormSchema.safeParse({ ...base, captionMaxChars: "0" }).success).toBe(false);
    expect(specFormSchema.safeParse({ ...base, rateLimitPerHour: "" }).success).toBe(false);
    expect(
      specFormSchema.safeParse({ ...base, minDurationSeconds: "900", maxDurationSeconds: "60" })
        .success,
    ).toBe(false);
    expect(specFormSchema.safeParse({ ...base, titleMaxChars: "" }).success).toBe(true);
  });
});
