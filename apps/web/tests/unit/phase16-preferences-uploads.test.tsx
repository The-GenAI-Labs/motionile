import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as mediaUsagePage from "@/app/(super-admin)/admin/media-usage/page";
import { adminNavigation } from "@/config/navigation";
import {
  createSceneUploadFormSchema,
  SCENE_UPLOAD_DEFAULT_MAX_BYTES,
  uploadSizeLabel,
} from "@/features/generation/schemas/scene-media.schema";
import { readOnboarding, updateOnboarding } from "@/features/onboarding/api/onboarding.api";
import { loadOnboarding } from "@/features/onboarding/hooks/use-onboarding";
import { legacyUpdate } from "@/features/onboarding/legacy-onboarding";
import { LEGACY_ONBOARDING_STORAGE_KEY } from "@/features/onboarding/schemas/onboarding.schema";
import { ApiError } from "@/lib/api/api-error";

const { requirePermissions } = vi.hoisted(() => ({
  requirePermissions: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/lib/auth/require-permissions", () => ({ requirePermissions }));
vi.mock("@/features/onboarding/api/onboarding.api", () => ({
  readOnboarding: vi.fn(),
  updateOnboarding: vi.fn(),
}));
vi.mock("@/features/admin-media/components/media-usage-panel", () => ({
  MediaUsagePanel: () => <div role="region" aria-label="Media usage panel" />,
}));

const fresh = { tourStarted: false, tourDismissed: false, welcomeDismissedFor: null };
const ENTRY = "0199aabb-1111-7111-8111-00000000000c";
const MEBIBYTE = 1024 * 1024;

const imageOf = (bytes: number, type = "image/png") =>
  new File([new Uint8Array(bytes)], "scene.png", { type });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("media usage permission", () => {
  it("guards the media usage page with media.usage.read", async () => {
    render(await mediaUsagePage.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["media.usage.read"]);
  });

  it("lists the page in the admin navigation behind media.usage.read", () => {
    const item = adminNavigation.items.find((entry) => entry.href === "/admin/media-usage");
    expect(item?.permission).toBe("media.usage.read");
  });
});

describe("legacy onboarding migration", () => {
  it("sends only what the account does not already have", () => {
    const stored = {
      state: { guideStarted: true, guideDismissed: true, welcomeDismissedFor: ENTRY },
      version: 0,
    };

    expect(legacyUpdate(stored, fresh)).toEqual({
      tourStarted: true,
      tourDismissed: true,
      welcomeDismissedFor: ENTRY,
    });
    expect(
      legacyUpdate(stored, {
        tourStarted: true,
        tourDismissed: false,
        welcomeDismissedFor: "0199aabb-1111-7111-8111-00000000000d",
      }),
    ).toEqual({ tourDismissed: true });
  });

  it("never moves the tour backwards and ignores unreadable values", () => {
    expect(
      legacyUpdate({ state: { guideStarted: false, guideDismissed: false } }, fresh),
    ).toBeNull();
    expect(legacyUpdate({ state: { welcomeDismissedFor: "not-a-ledger-id" } }, fresh)).toBeNull();
    expect(legacyUpdate("garbage", fresh)).toBeNull();
    expect(legacyUpdate(null, fresh)).toBeNull();
  });
});

describe("scene upload cap from the runtime setting", () => {
  it("accepts an image within the configured cap and refuses one above it", () => {
    const schema = createSceneUploadFormSchema(2 * MEBIBYTE);

    expect(schema.safeParse({ file: imageOf(2 * MEBIBYTE), rightsAttested: true }).success).toBe(
      true,
    );
    const refused = schema.safeParse({ file: imageOf(2 * MEBIBYTE + 1), rightsAttested: true });
    expect(refused.success).toBe(false);
    expect(refused.error?.issues[0]?.message).toBe("Choose an image of 2 MB or less.");
  });

  it("labels the cap in megabytes and keeps 10 MB as the fallback", () => {
    expect(SCENE_UPLOAD_DEFAULT_MAX_BYTES).toBe(10 * MEBIBYTE);
    expect(uploadSizeLabel(SCENE_UPLOAD_DEFAULT_MAX_BYTES)).toBe("10 MB");
    expect(uploadSizeLabel(1.5 * MEBIBYTE)).toBe("1.5 MB");
  });
});

describe("legacy onboarding migration against the server", () => {
  const refused = () =>
    new ApiError({
      kind: "http",
      status: 422,
      code: "welcome_entry_invalid",
      title: "The entry is not your welcome credit grant",
      detail: null,
    });

  const store = (state: object) => {
    localStorage.setItem(LEGACY_ONBOARDING_STORAGE_KEY, JSON.stringify({ state }));
  };

  beforeEach(() => {
    localStorage.clear();
    vi.mocked(readOnboarding).mockResolvedValue(fresh);
  });

  it("keeps the tour state and drops a welcome entry that belongs to another account", async () => {
    store({ guideStarted: true, welcomeDismissedFor: ENTRY });
    vi.mocked(updateOnboarding)
      .mockRejectedValueOnce(refused())
      .mockResolvedValueOnce({ ...fresh, tourStarted: true });

    const state = await loadOnboarding();

    expect(vi.mocked(updateOnboarding).mock.calls.map((call) => call[0])).toEqual([
      { tourStarted: true, welcomeDismissedFor: ENTRY },
      { tourStarted: true },
    ]);
    expect(state).toEqual({ ...fresh, tourStarted: true });
    expect(localStorage.getItem(LEGACY_ONBOARDING_STORAGE_KEY)).toBeNull();
  });

  it("clears a refused welcome entry without another request when nothing else migrates", async () => {
    store({ welcomeDismissedFor: ENTRY });
    vi.mocked(updateOnboarding).mockRejectedValueOnce(refused());

    const state = await loadOnboarding();

    expect(updateOnboarding).toHaveBeenCalledTimes(1);
    expect(state).toEqual(fresh);
    expect(localStorage.getItem(LEGACY_ONBOARDING_STORAGE_KEY)).toBeNull();
  });

  it("keeps the browser state for a later attempt when the server fails for another reason", async () => {
    store({ welcomeDismissedFor: ENTRY });
    vi.mocked(updateOnboarding).mockRejectedValueOnce(
      new ApiError({
        kind: "network",
        status: null,
        code: "network_error",
        title: "x",
        detail: null,
      }),
    );

    await expect(loadOnboarding()).rejects.toBeInstanceOf(ApiError);
    expect(localStorage.getItem(LEGACY_ONBOARDING_STORAGE_KEY)).not.toBeNull();
  });
});
