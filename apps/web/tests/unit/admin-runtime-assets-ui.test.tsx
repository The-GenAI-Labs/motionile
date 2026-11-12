import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EditRuntimeAssetDialog } from "@/features/admin-runtime-assets/components/edit-runtime-asset-dialog";
import { RuntimeAssetEnabledToggle } from "@/features/admin-runtime-assets/components/runtime-asset-enabled-toggle";
import { RuntimeAssetPreview } from "@/features/admin-runtime-assets/components/runtime-asset-preview";
import { RuntimeAssetsTable } from "@/features/admin-runtime-assets/components/runtime-assets-table";
import { UploadRuntimeAssetDialog } from "@/features/admin-runtime-assets/components/upload-runtime-asset-dialog";
import { ApiError } from "@/lib/api/api-error";

import { ASSET_ID, disabledModel, runtimeAsset } from "./admin-runtime-assets-fixtures";
import { renderWithQuery } from "./render-with-query";

const api = vi.hoisted(() => ({
  listRuntimeAssets: vi.fn(),
  uploadRuntimeAsset: vi.fn(),
  updateRuntimeAsset: vi.fn(),
  enableRuntimeAsset: vi.fn(),
  disableRuntimeAsset: vi.fn(),
}));

vi.mock("@/features/admin-runtime-assets/api/admin-runtime-assets.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...api,
}));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const withNuqs = (ui: ReactElement, searchParams = "") => (
  <NuqsTestingAdapter searchParams={searchParams}>{ui}</NuqsTestingAdapter>
);

type User = ReturnType<typeof userEvent.setup>;

const enterText = async (user: User, field: HTMLElement, text: string) => {
  await user.click(field);
  await user.paste(text);
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(560);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("runtime assets table", () => {
  it("lists assets with their kind, size, licence and status", async () => {
    api.listRuntimeAssets.mockResolvedValue({
      items: [runtimeAsset(), disabledModel],
      nextCursor: null,
    });
    renderWithQuery(withNuqs(<RuntimeAssetsTable />));

    const table = await screen.findByRole("table", { name: "Runtime assets" });

    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Preview", "Asset", "Kind", "Size", "Licence", "Status", "Added", "Actions"]);
    const first = within(within(table).getByRole("row", { name: /Check mark/ }));
    expect(first.getByRole("cell", { name: "Lottie animation" })).toBeInTheDocument();
    expect(first.getByRole("cell", { name: "1.7 KB" })).toBeInTheDocument();
    expect(first.getByRole("link", { name: "CC0-1.0" })).toHaveAttribute(
      "href",
      "https://creativecommons.org/publicdomain/zero/1.0/",
    );
    expect(first.getByText("Enabled")).toBeInTheDocument();
    const second = within(within(table).getByRole("row", { name: /Phone/ }));
    expect(second.getByRole("cell", { name: "3D model (GLB)" })).toBeInTheDocument();
    expect(second.getByText("Disabled")).toBeInTheDocument();
    expect(second.getByText("No preview")).toBeInTheDocument();
  });

  it("passes the filters from the address to the API", async () => {
    api.listRuntimeAssets.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(withNuqs(<RuntimeAssetsTable />, "?kind=gltf&enabled=false"));

    expect(await screen.findByText("No runtime assets match these filters.")).toBeInTheDocument();
    expect(api.listRuntimeAssets).toHaveBeenCalledWith({ kind: "gltf", enabled: false }, undefined);
  });

  it("shows the mapped error with a retry", async () => {
    api.listRuntimeAssets.mockRejectedValue(problem("forbidden", 403));
    renderWithQuery(withNuqs(<RuntimeAssetsTable />));

    expect(
      await screen.findByText("Your account is not allowed to manage runtime assets."),
    ).toBeInTheDocument();
  });
});

describe("runtime asset preview", () => {
  it("shows the presigned preview image", () => {
    renderWithQuery(<RuntimeAssetPreview asset={runtimeAsset()} />);

    expect(screen.getByRole("img", { name: "Preview of Check mark" })).toHaveAttribute(
      "src",
      runtimeAsset().previewUrl,
    );
  });

  it("refuses a preview that is not a web link", () => {
    renderWithQuery(
      <RuntimeAssetPreview asset={runtimeAsset({ previewUrl: "javascript:alert(1)" })} />,
    );

    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("No preview")).toBeInTheDocument();
  });
});

describe("enable and disable", () => {
  it("asks before disabling an asset", async () => {
    const user = userEvent.setup();
    api.disableRuntimeAsset.mockResolvedValue(runtimeAsset({ enabled: false }));
    api.listRuntimeAssets.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(<RuntimeAssetEnabledToggle asset={runtimeAsset()} />);

    await user.click(screen.getByRole("button", { name: "Disable Check mark" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Disable this asset?" });
    expect(api.disableRuntimeAsset).not.toHaveBeenCalled();
    expect(dialog).toHaveTextContent("Finished videos are unaffected.");

    await user.click(within(dialog).getByRole("button", { name: "Disable" }));

    expect(api.disableRuntimeAsset).toHaveBeenCalledWith(ASSET_ID);
  });

  it("enables a disabled asset and shows API errors in the dialog", async () => {
    const user = userEvent.setup();
    api.enableRuntimeAsset.mockRejectedValueOnce(problem("runtime_asset_not_found", 404));
    renderWithQuery(<RuntimeAssetEnabledToggle asset={disabledModel} />);

    await user.click(screen.getByRole("button", { name: "Enable Phone" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Enable this asset?" });
    await user.click(within(dialog).getByRole("button", { name: "Enable" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This asset no longer exists. Reload the list.",
    );
  });

  it("never offers to enable an asset that requires attribution", () => {
    renderWithQuery(
      <RuntimeAssetEnabledToggle
        asset={runtimeAsset({ enabled: false, attributionRequired: true })}
      />,
    );

    expect(
      screen.getByRole("button", { name: "Check mark requires attribution and cannot be enabled" }),
    ).toBeDisabled();
  });
});

describe("upload dialog", () => {
  const openDialog = async (user: User) => {
    renderWithQuery(<UploadRuntimeAssetDialog />);
    await user.click(screen.getByRole("button", { name: "Upload asset" }));
    return await screen.findByRole("dialog", { name: "Upload a runtime asset" });
  };

  it("labels every field and validates before sending", async () => {
    const user = userEvent.setup();
    const dialog = await openDialog(user);

    for (const name of [
      "Kind",
      "Slug",
      "File",
      "Preview image (optional)",
      "Title",
      "Tags",
      "Description",
      "Licence",
      "Author",
      "Licence URL",
      "Source URL",
    ]) {
      expect(within(dialog).getByLabelText(name)).toBeInTheDocument();
    }
    expect(
      within(dialog).getByRole("checkbox", { name: "The licence requires attribution" }),
    ).not.toBeChecked();

    await user.click(within(dialog).getByRole("button", { name: "Upload asset" }));

    expect(await within(dialog).findByText("Choose a file to upload.")).toBeInTheDocument();
    expect(within(dialog).getByText("Title is required.")).toBeInTheDocument();
    expect(api.uploadRuntimeAsset).not.toHaveBeenCalled();
  });

  it("uploads the file with its licence record and closes on success", async () => {
    const user = userEvent.setup();
    api.uploadRuntimeAsset.mockResolvedValue(runtimeAsset({ enabled: false }));
    api.listRuntimeAssets.mockResolvedValue({ items: [], nextCursor: null });
    const dialog = await openDialog(user);
    const content = new File([new Uint8Array(32)], "phone.glb", { type: "model/gltf-binary" });

    await user.selectOptions(within(dialog).getByLabelText("Kind"), "gltf");
    await user.upload(within(dialog).getByLabelText("File"), content);
    await enterText(user, within(dialog).getByRole("textbox", { name: "Slug" }), "device-phone");
    await enterText(user, within(dialog).getByRole("textbox", { name: "Title" }), "Phone");
    await enterText(user, within(dialog).getByRole("textbox", { name: "Tags" }), "device, phone");
    await enterText(
      user,
      within(dialog).getByRole("textbox", { name: "Description" }),
      "An unbranded phone.",
    );
    await enterText(user, within(dialog).getByRole("textbox", { name: "Author" }), "Motionile");
    await enterText(
      user,
      within(dialog).getByRole("textbox", { name: "Source URL" }),
      "https://example.com/phone",
    );
    await user.click(within(dialog).getByRole("button", { name: "Upload asset" }));

    await vi.waitFor(() => {
      expect(api.uploadRuntimeAsset).toHaveBeenCalledTimes(1);
    });
    expect(api.uploadRuntimeAsset).toHaveBeenCalledWith({
      file: content,
      metadata: {
        kind: "gltf",
        slug: "device-phone",
        title: "Phone",
        description: "An unbranded phone.",
        tags: ["device", "phone"],
        licence: "CC0-1.0",
        licenceUrl: "https://creativecommons.org/publicdomain/zero/1.0/",
        sourceUrl: "https://example.com/phone",
        author: "Motionile",
        attributionRequired: false,
      },
    });
    await vi.waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });

  it("maps a rejected file to guidance and keeps the dialog open", async () => {
    const user = userEvent.setup();
    api.uploadRuntimeAsset.mockRejectedValue(problem("lottie_expression", 422));
    const dialog = await openDialog(user);

    await user.upload(
      within(dialog).getByLabelText("File"),
      new File([new Uint8Array(8)], "check.json", { type: "application/json" }),
    );
    await enterText(user, within(dialog).getByRole("textbox", { name: "Slug" }), "icon-check");
    await enterText(user, within(dialog).getByRole("textbox", { name: "Title" }), "Check");
    await enterText(user, within(dialog).getByRole("textbox", { name: "Description" }), "A tick.");
    await enterText(user, within(dialog).getByRole("textbox", { name: "Author" }), "Motionile");
    await enterText(
      user,
      within(dialog).getByRole("textbox", { name: "Source URL" }),
      "https://example.com/check",
    );
    await user.click(within(dialog).getByRole("button", { name: "Upload asset" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("uses expressions");
    expect(screen.getByRole("dialog", { name: "Upload a runtime asset" })).toBeInTheDocument();
  });
});

describe("edit dialog", () => {
  it("prefills the record without file, kind or slug fields and saves only changes", async () => {
    const user = userEvent.setup();
    api.updateRuntimeAsset.mockResolvedValue(runtimeAsset({ title: "Tick" }));
    api.listRuntimeAssets.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(<EditRuntimeAssetDialog asset={runtimeAsset()} />);

    await user.click(screen.getByRole("button", { name: "Edit Check mark" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit runtime asset" });
    expect(within(dialog).queryByLabelText("File")).toBeNull();
    expect(within(dialog).queryByLabelText("Slug")).toBeNull();
    const title = within(dialog).getByRole("textbox", { name: "Title" });
    expect(title).toHaveValue("Check mark");
    expect(within(dialog).getByRole("textbox", { name: "Tags" })).toHaveValue("icon, success");

    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Change at least one field before saving.",
    );

    await user.clear(title);
    await user.paste("Tick");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await vi.waitFor(() => {
      expect(api.updateRuntimeAsset).toHaveBeenCalledWith(ASSET_ID, { title: "Tick" });
    });
  });
});
