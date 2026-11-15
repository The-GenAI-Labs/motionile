import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrandEditorLoader } from "@/features/brand/components/brand-editor";
import { BrandPreview, translucent } from "@/features/brand/components/brand-preview";
import { BrandProfileList } from "@/features/brand/components/brand-profile-list";
import { FontPicker } from "@/features/brand/components/font-picker";
import { profileToForm } from "@/features/brand/schemas/brand.schema";
import { ApiError } from "@/lib/api/api-error";

import {
  BRAND_VOICE_ID,
  brandSettings,
  fonts,
  logo,
  profile,
  PROFILE_ID,
  SECOND_PROFILE_ID,
} from "./brand-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const brandApi = vi.hoisted(() => ({
  listBrandProfiles: vi.fn(),
  getBrandProfile: vi.fn(),
  createBrandProfile: vi.fn(),
  updateBrandProfile: vi.fn(),
  deleteBrandProfile: vi.fn(),
  setDefaultBrandProfile: vi.fn(),
  uploadBrandLogo: vi.fn(),
  deleteBrandLogo: vi.fn(),
  suggestBrandPalette: vi.fn(),
  previewBrandPronunciation: vi.fn(),
  listBrandFonts: vi.fn(),
  getBrandPreview: vi.fn(),
  requestBrandPreview: vi.fn(),
}));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn(), evaluatedFlags: vi.fn() }));
const voicesApi = vi.hoisted(() => ({ listVoices: vi.fn() }));
const usersApi = vi.hoisted(() => ({ userPreferences: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("@/features/brand/api/brand.api", () => brandApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);
vi.mock("@/features/voices/api/voices.api", () => voicesApi);
vi.mock("@/features/users/api/users.api", () => usersApi);
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const voice = {
  id: BRAND_VOICE_ID,
  kind: "builtin",
  name: "Aria",
  language: "en",
  status: "ready",
  hasPreview: true,
  labels: {},
  tags: [],
  createdAt: "2026-10-01T10:00:00Z",
  updatedAt: "2026-10-01T10:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  brandApi.listBrandProfiles.mockResolvedValue({
    items: [profile(), profile({ id: SECOND_PROFILE_ID, name: "Side project", isDefault: false })],
    nextCursor: null,
  });
  brandApi.getBrandProfile.mockResolvedValue(profile());
  brandApi.listBrandFonts.mockResolvedValue({ items: fonts });
  brandApi.getBrandPreview.mockResolvedValue(null);
  brandApi.createBrandProfile.mockImplementation((input: { name: string }) =>
    Promise.resolve(profile({ id: SECOND_PROFILE_ID, name: input.name })),
  );
  brandApi.updateBrandProfile.mockImplementation((_: string, input: object) =>
    Promise.resolve(profile(input)),
  );
  brandApi.setDefaultBrandProfile.mockResolvedValue(
    profile({ id: SECOND_PROFILE_ID, isDefault: true }),
  );
  brandApi.deleteBrandProfile.mockResolvedValue(undefined);
  brandApi.uploadBrandLogo.mockResolvedValue(profile({ logo: logo() }));
  brandApi.previewBrandPronunciation.mockResolvedValue({
    audioUrl: "https://media.motionile.test/voice-preview/acme.mp3",
    durationMs: 900,
    expiresAt: "2026-11-06T12:00:00Z",
    method: "substitution",
  });
  platformApi.publicSettings.mockResolvedValue(brandSettings);
  platformApi.evaluatedFlags.mockResolvedValue({ flags: {} });
  voicesApi.listVoices.mockResolvedValue({ items: [voice], nextCursor: null });
  usersApi.userPreferences.mockResolvedValue({
    captionsEnabled: true,
    defaultAspect: "16:9",
    defaultStyle: null,
    defaultVoiceId: null,
    depth: "standard",
    language: "en",
    pace: "normal",
    memoryEnabled: true,
    webSearchDefault: "auto",
  });
});

describe("BrandProfileList", () => {
  it("lists profiles with the default marked and their colours", async () => {
    renderWithQuery(<BrandProfileList />);
    const list = await screen.findByRole("list", { name: "Brand profiles" });
    expect(within(list).getAllByRole("heading", { level: 2 })).toHaveLength(2);
    expect(within(list).getByText("Default")).toBeInTheDocument();
    expect(screen.getAllByRole("list", { name: "Colours of Acme Learning" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Edit Side project" })).toHaveAttribute(
      "href",
      `/brand/${SECOND_PROFILE_ID}`,
    );
  });

  it("makes a profile the default and deletes one after confirmation", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandProfileList />);
    await user.click(await screen.findByRole("button", { name: "Make default Side project" }));
    await waitFor(() => {
      expect(brandApi.setDefaultBrandProfile).toHaveBeenCalledWith(SECOND_PROFILE_ID);
    });
    await user.click(screen.getByRole("button", { name: "Delete Side project" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Delete Side project?" });
    await user.click(within(dialog).getByRole("button", { name: "Delete profile" }));
    await waitFor(() => {
      expect(brandApi.deleteBrandProfile).toHaveBeenCalledWith(SECOND_PROFILE_ID);
    });
  });

  it("invites the first profile when there is none", async () => {
    brandApi.listBrandProfiles.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(<BrandProfileList />);
    expect(await screen.findByRole("link", { name: "Create a brand profile" })).toHaveAttribute(
      "href",
      "/brand/new",
    );
  });
});

describe("BrandEditor for a new profile", () => {
  it("creates the profile and opens it to add a logo", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={null} />);
    const form = await screen.findByRole("form", { name: "New brand profile" });
    expect(within(form).getByText(/Save the profile first, then add a logo/)).toBeInTheDocument();
    expect(within(form).queryByRole("region", { name: "Rendered stills" })).not.toBeInTheDocument();
    await user.type(within(form).getByRole("textbox", { name: "Profile name" }), "Studio North");
    await user.type(
      within(form).getByRole("textbox", { name: "Default hashtags" }),
      "#design craft",
    );
    await user.click(within(form).getByRole("button", { name: "Create profile" }));
    await waitFor(() => {
      expect(brandApi.createBrandProfile).toHaveBeenCalled();
    });
    expect(nth(brandApi.createBrandProfile.mock.calls, 0)[0]).toMatchObject({
      name: "Studio North",
      isDefault: false,
      defaultHashtags: ["design", "craft"],
      headingFont: "inter",
    });
    expect(router.push).toHaveBeenCalledWith(`/brand/${SECOND_PROFILE_ID}`);
  });

  it("warns about low contrast and refuses to save until it is fixed", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={null} />);
    await user.type(await screen.findByRole("textbox", { name: "Profile name" }), "Low");
    const text = screen.getByRole("textbox", { name: "Text colour" });
    await user.clear(text);
    await user.type(text, "#222222");
    expect(screen.getByText(/colour pairs are too low in contrast/)).toBeInTheDocument();
    expect(screen.getByText(/Text on background: .*too low \(needs 4.50:1\)/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create profile" }));
    expect(
      await screen.findByText("Fix the colours with low contrast before saving."),
    ).toBeInTheDocument();
    expect(brandApi.createBrandProfile).not.toHaveBeenCalled();
  });

  it("explains a refusal from the server", async () => {
    const user = userEvent.setup();
    brandApi.createBrandProfile.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "brand_profile_limit",
        title: "Limit",
        detail: null,
      }),
    );
    renderWithQuery(<BrandEditorLoader profileId={null} />);
    await user.type(await screen.findByRole("textbox", { name: "Profile name" }), "One more");
    await user.click(screen.getByRole("button", { name: "Create profile" }));
    expect(await screen.findByText(/most brand profiles allowed/)).toBeInTheDocument();
  });
});

describe("BrandEditor for an existing profile", () => {
  it("offers rendered stills of the saved profile", async () => {
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    const region = await screen.findByRole("region", { name: "Rendered stills" });
    expect(await within(region).findByRole("button", { name: "Render preview" })).toBeEnabled();
    expect(brandApi.getBrandPreview).toHaveBeenCalledWith(PROFILE_ID);
  });

  it("saves only what changed", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    const niche = await screen.findByRole("textbox", { name: "Niche (optional)" });
    await user.clear(niche);
    await user.type(niche, "Chemistry");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => {
      expect(brandApi.updateBrandProfile).toHaveBeenCalledWith(PROFILE_ID, { niche: "Chemistry" });
    });
    expect(await screen.findByText("Brand profile saved.")).toBeInTheDocument();
  });

  it("needs a logo for the intro and the watermark and uploads one", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    expect(
      await screen.findByRole("switch", { name: "Open videos with a logo reveal" }),
    ).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Show the logo as a watermark" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Generate from logo" })).toBeDisabled();
    const file = new File(["png"], "logo.png", { type: "image/png" });
    await user.upload(screen.getByLabelText("Logo file"), file);
    await user.click(screen.getByRole("button", { name: "Upload logo" }));
    await waitFor(() => {
      expect(brandApi.uploadBrandLogo).toHaveBeenCalledWith(PROFILE_ID, file);
    });
    expect(await screen.findByRole("img", { name: "Logo of Acme Learning" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Open videos with a logo reveal" })).toBeEnabled();
  });

  it("refuses an unsupported logo file before uploading", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    await user.upload(
      await screen.findByLabelText("Logo file"),
      new File(["gif"], "logo.gif", { type: "image/gif" }),
    );
    expect(screen.getByText("Choose a PNG or SVG file.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload logo" })).toBeDisabled();
  });

  it("generates a readable palette from the logo and applies it", async () => {
    const user = userEvent.setup();
    brandApi.getBrandProfile.mockResolvedValue(profile({ logo: logo() }));
    brandApi.suggestBrandPalette.mockResolvedValue({
      palette: {
        background: "#101820",
        surface: "#1C2833",
        text: "#F5F7FA",
        mutedText: "#B8C2CC",
        accent: "#FFB000",
        secondary: "#4FA3D1",
      },
      report: { passes: true, checks: [] },
      swatches: [{ color: "#FFB000", share: 0.4 }],
      warnings: ["The accent was lightened to stay readable."],
    });
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    await user.click(await screen.findByRole("button", { name: "Generate from logo" }));
    expect(
      await screen.findByText("The accent was lightened to stay readable."),
    ).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Suggested colours" })).toHaveTextContent(
      "Accent #FFB000",
    );
    await user.click(screen.getByRole("button", { name: "Use these colours" }));
    expect(screen.getByRole("textbox", { name: "Accent colour" })).toHaveValue("#FFB000");
    expect(screen.getByRole("textbox", { name: "Background colour" })).toHaveValue("#101820");
  });

  it("plays a pronunciation preview with the chosen voice", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    const voiceSelect = await screen.findByRole("combobox", { name: "Preview voice" });
    await waitFor(() => {
      expect(voiceSelect).toHaveValue(BRAND_VOICE_ID);
    });
    await user.click(screen.getByRole("button", { name: "Hear it for term 1" }));
    await waitFor(() => {
      expect(brandApi.previewBrandPronunciation).toHaveBeenCalledWith({
        term: "Acme",
        spokenAs: "ak-mee",
        voiceId: BRAND_VOICE_ID,
      });
    });
    expect(await screen.findByLabelText("Pronunciation of Acme")).toHaveAttribute(
      "src",
      "https://media.motionile.test/voice-preview/acme.mp3",
    );
    await user.click(screen.getByRole("button", { name: "Add pronunciation" }));
    expect(screen.getByRole("textbox", { name: "Term 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hear it for term 2" })).toBeDisabled();
  });

  it("offers fonts with specimens and previews every aspect", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandEditorLoader profileId={PROFILE_ID} />);
    const heading = await screen.findByRole("group", { name: "Heading font" });
    expect(within(heading).getByRole("radio", { name: /Poppins/ })).toBeChecked();
    await user.click(within(heading).getByRole("radio", { name: /Fraunces/ }));
    expect(within(heading).getByRole("radio", { name: /Fraunces/ })).toBeChecked();
    const preview = screen.getByRole("region", { name: "Preview" });
    expect(within(preview).getByText("16:9 landscape")).toBeInTheDocument();
    expect(within(preview).getByText("9:16 portrait")).toBeInTheDocument();
    expect(within(preview).getByText("1:1 square")).toBeInTheDocument();
    await user.click(within(preview).getByRole("tab", { name: "End card" }));
    expect(within(preview).getAllByText("Follow for more")).toHaveLength(3);
    expect(within(preview).getAllByText("@acme")).toHaveLength(3);
  });
});

describe("brand pieces", () => {
  it("shows the Devanagari specimen only when asked", () => {
    const { rerender } = renderWithQuery(
      <FontPicker
        legend="Body font"
        fonts={fonts}
        value="inter"
        onChange={vi.fn()}
        weight={400}
        showDevanagari={false}
      />,
    );
    expect(screen.queryByText("नमस्ते, यह एक नमूना है")).not.toBeInTheDocument();
    rerender(
      <FontPicker
        legend="Body font"
        fonts={fonts}
        value="inter"
        onChange={vi.fn()}
        weight={400}
        showDevanagari
      />,
    );
    expect(screen.getAllByText("नमस्ते, यह एक नमूना है")).toHaveLength(1);
  });

  it("explains the intro needs a logo and builds translucent caption boxes", () => {
    renderWithQuery(<BrandPreview values={profileToForm(profile())} logoUrl={null} />);
    expect(translucent("#000000", 60)).toBe("rgb(0 0 0 / 0.60)");
    expect(translucent("black", 60)).toBeUndefined();
    expect(screen.getAllByText("Sunlight splits water molecules")).toHaveLength(3);
  });
});
