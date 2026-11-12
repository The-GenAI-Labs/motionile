import { describe, expect, it } from "vitest";

import {
  explainFailure,
  formatFieldProblems,
  generationErrorMessage,
  isPolicyRefusal,
  pinnedSkillReasonMessages,
} from "@/features/generation/errors";
import {
  defaultDisclosure,
  DEVTO_REASON,
  disclosureDescription,
  disclosureMethodOf,
  disclosureState,
  PLATFORM_REASON,
  REALISTIC_REASON,
} from "@/features/publish-composer/disclosure";
import { composerErrorMessage } from "@/features/publish-composer/errors";
import { ApiError } from "@/lib/api/api-error";

const problem = (
  code: string,
  options: {
    status?: number;
    detail?: string | null;
    extensions?: Record<string, string | number | boolean>;
    fieldErrors?: { field: string; message: string; type: string }[];
  } = {},
) =>
  new ApiError({
    kind: "http",
    status: options.status ?? 422,
    code,
    title: code,
    detail: options.detail ?? null,
    extensions: options.extensions ?? {},
    fieldErrors: options.fieldErrors ?? [],
  });

describe("safety and format messages", () => {
  it.each([
    ["content_blocked", "Motionile's safety checks refused this content"],
    ["content_held", "This needs a safety review before Motionile can use it"],
    ["safety_unavailable", "Motionile's safety checks are unavailable right now"],
    ["upload_malware_detected", "the malware scan found a threat"],
    ["upload_too_large_to_scan", "too large for the safety scan"],
    ["image_uploads_unavailable", "Image uploads are turned off"],
    ["format_unavailable", "That video type is not available right now"],
    ["format_fields_invalid", "Some details for this video type are missing"],
    ["disclosure_required", "must be labelled as made with AI on this platform"],
    ["rights_attestation_required", "Confirm that you own this image"],
    ["media_unavailable", "Scene images are turned off right now"],
    ["stock_unavailable", "Stock photo and video search is not available"],
    ["brand_profile_limit", "You already have the most brand profiles allowed"],
    ["logo_invalid", "This logo could not be used"],
    ["svg_unsafe", "This SVG uses features Motionile does not allow"],
    ["palette_contrast_low", "do not contrast enough to be readable"],
    ["font_unavailable", "That font is no longer available"],
  ])("explains %s", (code, text) => {
    expect(generationErrorMessage(problem(code))).toContain(text);
  });

  it("uses the policy message the server sends for a refusal it knows", () => {
    expect(generationErrorMessage(problem("policy_likeness"))).toBe(
      "Motionile does not create images of real people, logos, brands or readable text. Describe the scene without them and try again.",
    );
    expect(
      generationErrorMessage(
        problem("policy_violence", { detail: "Violent requests are refused." }),
      ),
    ).toBe("Violent requests are refused.");
    expect(generationErrorMessage(problem("policy_new_rule"))).toBe(
      "Motionile cannot make this request into a video. Change the topic or wording and try again.",
    );
  });

  it("names the allowed lengths and the logo problem from the extensions", () => {
    expect(
      generationErrorMessage(
        problem("format_duration_not_allowed", { extensions: { minSeconds: 15, maxSeconds: 60 } }),
      ),
    ).toBe(
      "This video type must be between 15 and 60 seconds long. Choose a length in that range.",
    );
    expect(
      generationErrorMessage(
        problem("svg_unsafe", { extensions: { reason: "svg_text_unsupported" } }),
      ),
    ).toBe(
      "This SVG contains text. Convert the text to outlines in your design tool and upload it again.",
    );
    expect(
      generationErrorMessage(problem("logo_invalid", { extensions: { reason: "logo_animated" } })),
    ).toBe("Animated PNG files cannot be used as a logo. Upload a still image.");
    expect(
      generationErrorMessage(
        problem("brand_profile_limit", { status: 409, extensions: { limit: 5 } }),
      ),
    ).toBe("You can have up to 5 brand profiles. Delete one before you create another.");
  });

  it("maps format field issues to plain messages per field", () => {
    expect(
      formatFieldProblems(
        problem("format_fields_invalid", {
          fieldErrors: [
            { field: "options.formatFields.startsAt", message: "past", type: "event_in_past" },
            { field: "options.formatFields", message: "Server text", type: "unknown_issue" },
          ],
        }),
      ),
    ).toEqual([
      { field: "options.formatFields.startsAt", message: "Choose a date and time in the future." },
      { field: "options.formatFields", message: "Server text" },
    ]);
    expect(formatFieldProblems(problem("content_blocked"))).toEqual([]);
  });

  it("has a message for every new pin reason", () => {
    expect(pinnedSkillReasonMessages["pin_system_format"]).toContain("video type option");
    expect(pinnedSkillReasonMessages["pin_format_limit"]).toBe("Pin at most one format skill.");
    expect(
      generationErrorMessage(
        problem("pinned_skills_unfit", { extensions: { reason: "pin_format_conflict" } }),
      ),
    ).toContain("built for a different video type");
  });

  it("treats safety refusals as refusals and explains review outcomes", () => {
    expect(isPolicyRefusal("safety_review_rejected")).toBe(true);
    expect(isPolicyRefusal("content_blocked")).toBe(true);
    expect(isPolicyRefusal("safety_review_expired")).toBe(false);
    expect(explainFailure("failed", "safety_review_rejected", null, null)).toEqual({
      title: "Request not supported",
      message:
        "A safety reviewer found that this video cannot be made. Your credits were returned. Change the topic or wording and try again.",
      refusal: true,
    });
    expect(explainFailure("failed", "safety_review_expired", null, null).message).toContain(
      "waited too long for a safety review",
    );
    expect(explainFailure("failed", "provenance_failed", null, null).message).toContain(
      "content credentials",
    );
  });

  it("explains render failures from runtime libraries", () => {
    expect(explainFailure("failed", "scene_too_heavy", null, null).message).toContain(
      "too heavy to render",
    );
    expect(explainFailure("failed", "shader_timeout", null, null).message).toContain(
      "took too long to render",
    );
    expect(explainFailure("failed", "webgl_unavailable", null, null).message).toContain(
      "3D renderer is unavailable",
    );
    expect(explainFailure("failed", "nondeterministic_loop", null, null).refusal).toBe(false);
  });

  it("explains render failures from curated runtime assets", () => {
    expect(explainFailure("failed", "runtime_assets_too_large", null, null).message).toContain(
      "more animated icons, 3D models and textures",
    );
    expect(explainFailure("failed", "runtime_asset_integrity", null, null).message).toContain(
      "could not be loaded",
    );
    expect(explainFailure("failed", "runtime_asset_integrity", null, null).refusal).toBe(false);
  });

  it("explains a disclosure refusal in the composer", () => {
    expect(composerErrorMessage(problem("disclosure_required"))).toBe(
      "This video must be labelled as made with AI on this platform, so the label cannot be turned off.",
    );
  });
});

describe("composer disclosure rules", () => {
  it("maps each platform to how the label is applied", () => {
    expect(disclosureMethodOf("youtube")).toBe("platform_field");
    expect(disclosureMethodOf("tiktok")).toBe("platform_field");
    expect(disclosureMethodOf("linkedin")).toBe("caption_line");
    expect(disclosureMethodOf("ghost")).toBe("article_line");
  });

  it("locks every platform for realistic media and DEV for every video", () => {
    expect(disclosureState("youtube", "realistic_synthetic", undefined)).toEqual({
      method: "platform_field",
      locked: true,
      reason: REALISTIC_REASON,
      defaultOn: true,
    });
    expect(disclosureState("devto", "ai_assisted", undefined)).toMatchObject({
      locked: true,
      reason: DEVTO_REASON,
    });
    expect(disclosureState("x", "ai_assisted", undefined)).toMatchObject({
      locked: false,
      reason: null,
      defaultOn: true,
    });
  });

  it("follows the server when it reports a lock or a method", () => {
    expect(
      disclosureState("instagram", "ai_assisted", {
        required: true,
        applied: true,
        locked: true,
        method: "content_credentials",
      }),
    ).toMatchObject({ locked: true, reason: PLATFORM_REASON, method: "content_credentials" });
  });

  it("leaves YouTube and LinkedIn off by default for an AI-assisted video", () => {
    expect(defaultDisclosure("youtube", "ai_assisted")).toBe(false);
    expect(defaultDisclosure("linkedin", "ai_assisted")).toBe(false);
    expect(defaultDisclosure("linkedin", "realistic_synthetic")).toBe(true);
    expect(defaultDisclosure("threads", "ai_assisted")).toBe(true);
  });

  it("describes the line or label it adds", () => {
    expect(
      disclosureDescription("linkedin", "LinkedIn", "caption_line", "realistic_synthetic"),
    ).toBe(
      'Adds "Made with AI: this video contains realistic AI-generated media." to the end of the post. LinkedIn may also show its own label because the video carries Content Credentials.',
    );
    expect(disclosureDescription("tiktok", "TikTok", "creator_in_app", "ai_assisted")).toBe(
      "You turn on TikTok's AI-generated content label when you finish the post in the TikTok app.",
    );
    expect(disclosureDescription("x", "X", "platform_field", "realistic_synthetic")).toBe(
      "Turns on X's own AI label for the post.",
    );
  });
});
