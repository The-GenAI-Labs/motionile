import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FontLibrary } from "@/features/admin-brand-fonts/components/font-library";
import {
  fontFormValues,
  toFontUpdate,
  weightsLabel,
} from "@/features/admin-brand-fonts/schemas/admin-brand-fonts.schema";
import type { AdminFont } from "@/features/admin-brand-fonts/types/admin-brand-fonts.types";
import { MediaUsagePanel } from "@/features/admin-media/components/media-usage-panel";
import { formatMicrosUsd } from "@/features/admin-media/usage";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const fontApi = vi.hoisted(() => ({ listFontLibrary: vi.fn(), updateFontLibraryEntry: vi.fn() }));
const mediaApi = vi.hoisted(() => ({ getMediaUsage: vi.fn() }));

vi.mock("@/features/admin-brand-fonts/api/admin-brand-fonts.api", () => fontApi);
vi.mock("@/features/admin-media/api/admin-media.api", () => mediaApi);

const font = (overrides: Partial<AdminFont> = {}): AdminFont => ({
  key: "inter",
  family: "Inter",
  category: "sans",
  scripts: ["latin"],
  weights: [100, 900],
  isVariable: true,
  isEnabled: true,
  licenseName: "SIL Open Font License 1.1",
  licenseUrl: "https://openfontlicense.org",
  upstreamUrl: "https://github.com/rsms/inter",
  sourcePackage: "@fontsource-variable/inter",
  sourceVersion: "5.3.0",
  reservedFontName: null,
  sortOrder: 10,
  profilesUsing: 4,
  createdAt: "2026-11-05T00:00:00Z",
  updatedAt: "2026-11-05T00:00:00Z",
  ...overrides,
});

const hind = font({
  key: "hind",
  family: "Hind",
  scripts: ["latin", "devanagari"],
  weights: [400, 700, 300],
  isVariable: false,
  sortOrder: 5,
  profilesUsing: 0,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("font library", () => {
  it("lists fonts in picker order with scripts, weights, license and use", async () => {
    fontApi.listFontLibrary.mockResolvedValue({ items: [font(), hind] });
    renderWithQuery(<FontLibrary />);

    const table = await screen.findByRole("table", { name: "Font library" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("Hind");
    const inter = within(within(table).getByRole("row", { name: /Inter/ }));
    expect(inter.getByText("100 to 900 (variable)")).toBeInTheDocument();
    expect(inter.getByRole("link", { name: "SIL Open Font License 1.1" })).toHaveAttribute(
      "href",
      "https://openfontlicense.org",
    );
    expect(inter.getByRole("switch", { name: "Offer Inter" })).toBeChecked();
    expect(
      within(within(table).getByRole("row", { name: /Hind/ })).getByText("Latin, Devanagari"),
    ).toBeInTheDocument();
  });

  it("turns a font off from the table", async () => {
    const user = userEvent.setup();
    fontApi.listFontLibrary.mockResolvedValue({ items: [font()] });
    fontApi.updateFontLibraryEntry.mockResolvedValue(font({ isEnabled: false }));
    renderWithQuery(<FontLibrary />);

    await user.click(await screen.findByRole("switch", { name: "Offer Inter" }));

    await waitFor(() => {
      expect(fontApi.updateFontLibraryEntry).toHaveBeenCalledWith("inter", { isEnabled: false });
    });
  });

  it("cannot offer a font with a Reserved Font Name", async () => {
    fontApi.listFontLibrary.mockResolvedValue({
      items: [font({ isEnabled: false, reservedFontName: "Inter Display" })],
    });
    renderWithQuery(<FontLibrary />);

    expect(await screen.findByRole("switch", { name: "Offer Inter" })).toBeDisabled();
    expect(screen.getByText("Reserved name")).toBeInTheDocument();
  });

  it("edits the license and position and sends only the changes", async () => {
    const user = userEvent.setup();
    fontApi.listFontLibrary.mockResolvedValue({ items: [font()] });
    fontApi.updateFontLibraryEntry.mockResolvedValue(font({ sortOrder: 2 }));
    renderWithQuery(<FontLibrary />);

    await user.click(await screen.findByRole("button", { name: "Edit Inter" }));
    const dialog = screen.getByRole("dialog", { name: "Edit Inter" });
    const position = within(dialog).getByRole("spinbutton", { name: "Position in the picker" });
    await user.clear(position);
    await user.type(position, "2");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(fontApi.updateFontLibraryEntry).toHaveBeenCalledWith("inter", { sortOrder: 2 });
    });
  });

  it("refuses an address that is not https and explains an empty change", async () => {
    const user = userEvent.setup();
    fontApi.listFontLibrary.mockResolvedValue({ items: [font()] });
    renderWithQuery(<FontLibrary />);

    await user.click(await screen.findByRole("button", { name: "Edit Inter" }));
    const dialog = screen.getByRole("dialog", { name: "Edit Inter" });
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Nothing changed. Edit a value before saving.",
    );

    const address = within(dialog).getByRole("textbox", { name: "License address" });
    await user.clear(address);
    await user.type(address, "http://example.com");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(
      await within(dialog).findByText("Enter an address that starts with https://."),
    ).toBeVisible();
    expect(fontApi.updateFontLibraryEntry).not.toHaveBeenCalled();
  });

  it("clears a reserved name with null and shows the server refusal", async () => {
    const reserved = font({ isEnabled: false, reservedFontName: "Inter Display" });
    expect(toFontUpdate({ ...fontFormValues(reserved), reservedFontName: "" }, reserved)).toEqual({
      reservedFontName: null,
    });
    expect(weightsLabel(hind)).toBe("300, 400, 700");

    const user = userEvent.setup();
    fontApi.listFontLibrary.mockResolvedValue({ items: [font()] });
    fontApi.updateFontLibraryEntry.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "font_reserved_name",
        title: "x",
        detail: null,
      }),
    );
    renderWithQuery(<FontLibrary />);
    await user.click(await screen.findByRole("button", { name: "Edit Inter" }));
    const dialog = screen.getByRole("dialog", { name: "Edit Inter" });
    await user.type(
      within(dialog).getByRole("textbox", { name: "Reserved Font Name (optional)" }),
      "Inter",
    );
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "A font with a Reserved Font Name cannot be offered",
    );
  });
});

describe("media usage", () => {
  it("formats provider cost from micro dollars", () => {
    expect(formatMicrosUsd(60_000)).toBe("$0.06");
    expect(formatMicrosUsd(33_600)).toBe("$0.0336");
    expect(formatMicrosUsd(0)).toBe("$0.00");
  });

  it("shows totals and the usage per provider, and changes the period", async () => {
    const user = userEvent.setup();
    mediaApi.getMediaUsage.mockResolvedValue({
      since: "2026-10-07T00:00:00Z",
      generatedImages: 12,
      stockSearches: 40,
      costMicrosUsd: 720_000,
      rows: [
        { provider: "openai", kind: "generated_image", count: 12, costMicrosUsd: 720_000 },
        { provider: "pixabay", kind: "stock_search", count: 40, costMicrosUsd: 0 },
      ],
    });
    renderWithQuery(<MediaUsagePanel />);

    const totals = await screen.findByRole("region", { name: "Totals" });
    expect(within(totals).getByText("Provider cost").nextSibling).toHaveTextContent("$0.72");
    const table = screen.getByRole("table", { name: "Media provider usage" });
    expect(within(table).getByRole("row", { name: /OpenAI/ })).toHaveTextContent(
      "Generated images",
    );
    expect(within(table).getByRole("row", { name: /Pixabay/ })).toHaveTextContent("$0.00");
    expect(mediaApi.getMediaUsage).toHaveBeenCalledWith(30);

    await user.click(screen.getByRole("button", { name: "Last 7 days" }));
    await waitFor(() => {
      expect(mediaApi.getMediaUsage).toHaveBeenLastCalledWith(7);
    });
  });

  it("explains a refused request", async () => {
    mediaApi.getMediaUsage.mockRejectedValue(
      new ApiError({ kind: "http", status: 403, code: "forbidden", title: "x", detail: null }),
    );
    renderWithQuery(<MediaUsagePanel />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your account is not allowed to see media usage.",
    );
  });
});
