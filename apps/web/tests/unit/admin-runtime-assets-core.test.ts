import { beforeEach, describe, expect, it, vi } from "vitest";

import { adminNavigation } from "@/config/navigation";
import { uploadRuntimeAsset } from "@/features/admin-runtime-assets/api/admin-runtime-assets.api";
import { adminRuntimeAssetErrorMessage } from "@/features/admin-runtime-assets/errors";
import { toRuntimeAssetFilters } from "@/features/admin-runtime-assets/hooks/use-runtime-asset-filters";
import { adminRuntimeAssetKeys } from "@/features/admin-runtime-assets/query-keys";
import {
  assetFormSchema,
  assetFormValues,
  emptyAssetFormValues,
  formatAssetSize,
  hasUpdateChanges,
  parseTags,
  PREVIEW_MAX_BYTES,
  RUNTIME_ASSET_MAX_BYTES,
  toUpdateInput,
  toUploadInput,
  uploadFormSchema,
} from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";
import { ApiError } from "@/lib/api/api-error";

import { runtimeAsset } from "./admin-runtime-assets-fixtures";

const client = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock("@/lib/api/client", () => ({ apiClient: client }));

const file = (size = 10, name = "check.json") =>
  new File([new Uint8Array(size)], name, { type: "application/json" });

const valid = {
  ...emptyAssetFormValues,
  slug: "icon-check",
  title: "Check mark",
  description: "A check mark that draws itself.",
  tags: "icon, Success, icon",
  sourceUrl: "https://example.com/assets/check",
  author: "Motionile",
};

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("runtime asset form schema", () => {
  it("defaults to a CC0 Lottie that does not need attribution", () => {
    expect(emptyAssetFormValues).toMatchObject({
      kind: "lottie",
      licence: "CC0-1.0",
      licenceUrl: "https://creativecommons.org/publicdomain/zero/1.0/",
      attributionRequired: false,
    });
  });

  it("requires a file for uploads only", () => {
    expect(uploadFormSchema.safeParse(valid).success).toBe(false);
    expect(uploadFormSchema.safeParse({ ...valid, file: file() }).success).toBe(true);
    expect(assetFormSchema.safeParse(valid).success).toBe(true);
  });

  it("accepts only slugs the API accepts", () => {
    for (const slug of ["", "Icon", "icon check", "icon--check", "-icon", "x".repeat(65)]) {
      expect(assetFormSchema.safeParse({ ...valid, slug }).success).toBe(false);
    }
    expect(assetFormSchema.safeParse({ ...valid, slug: "device-phone-2" }).success).toBe(true);
  });

  it("bounds the tags and requires https links", () => {
    const many = Array.from({ length: 13 }, (_, index) => `t${String(index)}`).join(",");
    for (const tags of [many, "two words", "a".repeat(33)]) {
      expect(assetFormSchema.safeParse({ ...valid, tags }).success).toBe(false);
    }
    for (const sourceUrl of ["http://example.com", "javascript:alert(1)", "https://a b"]) {
      expect(assetFormSchema.safeParse({ ...valid, sourceUrl }).success).toBe(false);
    }
  });

  it("limits the file and preview sizes", () => {
    const big = Object.defineProperty(file(1), "size", { value: RUNTIME_ASSET_MAX_BYTES + 1 });
    const bigPreview = Object.defineProperty(file(1, "p.png"), "size", {
      value: PREVIEW_MAX_BYTES + 1,
    });

    expect(uploadFormSchema.safeParse({ ...valid, file: big }).success).toBe(false);
    expect(
      uploadFormSchema.safeParse({ ...valid, file: file(), preview: bigPreview }).success,
    ).toBe(false);
    expect(uploadFormSchema.safeParse({ ...valid, file: file(0) }).success).toBe(false);
  });

  it("normalises tags to unique lowercase words", () => {
    expect(parseTags(" icon, Success ,icon,, ")).toEqual(["icon", "success"]);
  });
});

describe("upload and update inputs", () => {
  it("builds the upload input with parsed tags and an optional preview", () => {
    const content = file();
    const preview = file(4, "preview.png");

    expect(toUploadInput({ ...valid, file: content })).toEqual({
      file: content,
      metadata: {
        kind: "lottie",
        slug: "icon-check",
        title: "Check mark",
        description: "A check mark that draws itself.",
        tags: ["icon", "success"],
        licence: "CC0-1.0",
        licenceUrl: "https://creativecommons.org/publicdomain/zero/1.0/",
        sourceUrl: "https://example.com/assets/check",
        author: "Motionile",
        attributionRequired: false,
      },
    });
    expect(toUploadInput({ ...valid, file: content, preview }).preview).toBe(preview);
    expect(() => toUploadInput(valid)).toThrow("A file is required.");
  });

  it("sends only changed fields when editing", () => {
    const asset = runtimeAsset();
    const unchanged = toUpdateInput(assetFormValues(asset), asset);
    const changed = toUpdateInput(
      { ...assetFormValues(asset), title: "Tick", tags: "icon", attributionRequired: true },
      asset,
    );

    expect(hasUpdateChanges(unchanged)).toBe(false);
    expect(changed).toEqual({ title: "Tick", tags: ["icon"], attributionRequired: true });
  });

  it("posts multipart form data with comma separated tags", async () => {
    client.post.mockResolvedValue({ data: runtimeAsset() });
    const content = file();

    await uploadRuntimeAsset(toUploadInput({ ...valid, file: content }));

    const [url, body, options] = client.post.mock.calls[0] as [string, FormData, object];
    expect(url).toBe("/v1/admin/runtime-assets");
    expect(body.get("file")).toBe(content);
    expect(body.get("preview")).toBeNull();
    expect(body.get("tags")).toBe("icon,success");
    expect(body.get("kind")).toBe("lottie");
    expect(body.get("attributionRequired")).toBe("false");
    expect(options).toMatchObject({ authenticated: true });
  });
});

describe("filters, keys, errors and navigation", () => {
  it("passes only chosen filters", () => {
    expect(toRuntimeAssetFilters({ kind: null, enabled: null })).toEqual({});
    expect(toRuntimeAssetFilters({ kind: "gltf", enabled: false })).toEqual({
      kind: "gltf",
      enabled: false,
    });
    expect(adminRuntimeAssetKeys.assetList({ kind: "gltf" })).toEqual([
      "admin-runtime-assets",
      "assets",
      "list",
      { kind: "gltf" },
    ]);
  });

  it("maps problem codes to guidance", () => {
    expect(adminRuntimeAssetErrorMessage(problem("lottie_expression", 422))).toContain(
      "expressions",
    );
    expect(adminRuntimeAssetErrorMessage(problem("gltf_external_uri", 422))).toContain(
      "external file",
    );
    expect(adminRuntimeAssetErrorMessage(problem("anything", 413))).toContain("16 MB");
  });

  it("formats sizes for the table", () => {
    expect(formatAssetSize(512)).toBe("512 B");
    expect(formatAssetSize(1736)).toBe("1.7 KB");
    expect(formatAssetSize(2_500_000)).toBe("2.4 MB");
  });

  it("links the page from the admin navigation behind its permission", () => {
    expect(adminNavigation.items).toContainEqual(
      expect.objectContaining({
        title: "Runtime assets",
        href: "/admin/runtime-assets",
        permission: "runtime.assets.manage",
      }),
    );
  });
});
