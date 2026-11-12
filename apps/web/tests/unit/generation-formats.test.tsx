import { zodResolver } from "@hookform/resolvers/zod";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useForm } from "react-hook-form";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrandSelect } from "@/features/generation/components/brand-select";
import { DurationField } from "@/features/generation/components/duration-field";
import { EstimatePanel } from "@/features/generation/components/estimate-panel";
import { FormatFields } from "@/features/generation/components/format-fields";
import { mediaNotice, MediaOptionField } from "@/features/generation/components/media-option-field";
import {
  presetsText,
  safeThumbnail,
  VideoTypePicker,
} from "@/features/generation/components/video-type-picker";
import { durationRangeOf, findFormat } from "@/features/generation/hooks/use-formats";
import {
  buildFormatFields,
  emptyFormatFieldsDraft,
  formatDraftIssues,
  formatFieldServerMessages,
  readyFormatFields,
} from "@/features/generation/schemas/format-fields.schema";
import {
  brandRequestOptions,
  buildCreateRequest,
  buildEstimateRequest,
  createJobFormSchema,
  type CreateJobFormValues,
  decodeEstimateSignature,
  estimateSignature,
} from "@/features/generation/schemas/generation.schema";
import type { FieldsKind } from "@/features/generation/types/generation.types";

import { profile, SECOND_PROFILE_ID } from "./brand-fixtures";
import { formatList } from "./format-fixtures";
import { estimateView } from "./generation-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const brandApi = vi.hoisted(() => ({ listBrandProfiles: vi.fn() }));
const creditsApi = vi.hoisted(() => ({ getWallet: vi.fn() }));

vi.mock("@/features/brand/api/brand.api", () => brandApi);
vi.mock("@/features/credits/api/credits.api", () => creditsApi);

const baseValues = (overrides: Partial<CreateJobFormValues> = {}): CreateJobFormValues => ({
  topicId: null,
  topicTitle: null,
  query: "Launch our new app",
  durationSeconds: 30,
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

const productDraft = () => {
  const draft = emptyFormatFieldsDraft();
  draft.product = {
    productName: "Flowboard",
    ctaText: "Start free",
    offer: "",
    url: "https://flowboard.example",
    keyFeatures: "Boards\nTimelines\n",
  };
  return draft;
};

beforeEach(() => {
  vi.clearAllMocks();
  creditsApi.getWallet.mockResolvedValue({
    available: 500,
    balance: 500,
    reserved: 0,
    expiringSoon: [],
  });
  brandApi.listBrandProfiles.mockResolvedValue({
    items: [profile(), profile({ id: SECOND_PROFILE_ID, name: "Side project", isDefault: false })],
    nextCursor: null,
  });
});

describe("format field drafts", () => {
  it("builds product fields only when the draft is complete", () => {
    expect(readyFormatFields("product", emptyFormatFieldsDraft())).toBeNull();
    expect(
      formatDraftIssues("product", emptyFormatFieldsDraft()).map((issue) => issue.message),
    ).toEqual([
      "Enter the product name.",
      "Enter the call to action, for example Start your free trial.",
    ]);
    expect(readyFormatFields("product", productDraft())).toEqual({
      kind: "product",
      productName: "Flowboard",
      ctaText: "Start free",
      offer: null,
      url: "https://flowboard.example",
      keyFeatures: ["Boards", "Timelines"],
    });
    const insecure = productDraft();
    insecure.product.url = "http://flowboard.example";
    expect(formatDraftIssues("product", insecure)[0]?.message).toBe(
      "Use an address that starts with https://.",
    );
  });

  it("refuses past events and sends the time with seconds", () => {
    const draft = emptyFormatFieldsDraft();
    draft.event = {
      title: "Launch night",
      date: "2026-12-01",
      startTime: "18:30",
      timezone: "Asia/Kolkata",
      place: "Online",
      ctaText: "",
    };
    expect(formatDraftIssues("event", draft, "2026-11-06")).toEqual([]);
    expect(buildFormatFields("event", draft)).toMatchObject({
      kind: "event",
      startTime: "18:30:00",
      ctaText: null,
    });
    expect(formatDraftIssues("event", draft, "2026-12-02")).toEqual([
      { path: ["date"], message: "Choose a date that has not passed yet." },
    ]);
  });

  it("checks the table shape and builds rows of cells", () => {
    const draft = emptyFormatFieldsDraft();
    draft.dataTable = {
      columns: [{ value: "Year" }, { value: "Users" }],
      rows: [{ cells: [{ value: "2025" }, { value: "1200" }] }, { cells: [{ value: "2026" }] }],
      sourceNote: "Company records",
    };
    expect(formatDraftIssues("data_table", draft)).toContainEqual({
      path: ["rows", 1, "cells"],
      message: "Give every row one value per column.",
    });
    draft.dataTable.rows[1] = { cells: [{ value: "2026" }, { value: "2600" }] };
    expect(readyFormatFields("data_table", draft)).toEqual({
      kind: "data_table",
      columns: ["Year", "Users"],
      rows: [
        ["2025", "1200"],
        ["2026", "2600"],
      ],
      sourceNote: "Company records",
    });
  });

  it("builds quotations and keeps server messages about the fields", () => {
    const draft = emptyFormatFieldsDraft();
    draft.quotes.items = [{ text: "It saved us hours.", speaker: "Asha Rao", role: "" }];
    expect(readyFormatFields("quotes", draft)).toEqual({
      kind: "quotes",
      quotes: [{ text: "It saved us hours.", speaker: "Asha Rao", role: null }],
    });
    expect(readyFormatFields("none", draft)).toBeNull();
    expect(
      formatFieldServerMessages([
        { field: "options.formatFields.date", message: "The event date and time are in the past" },
        { field: "options.durationSeconds", message: "Too long" },
      ]),
    ).toEqual(["The event date and time are in the past"]);
  });
});

describe("create request with a video type", () => {
  it("sends the type, its fields, the media option and the brand choice", () => {
    const values = createJobFormSchema.parse(
      baseValues({
        videoType: "promo-ad",
        fieldsKind: "product",
        formatFields: productDraft(),
        brand: SECOND_PROFILE_ID,
        media: "stock_only",
      }),
    );
    const request = buildCreateRequest(values);
    expect(request.options).toMatchObject({
      videoType: "promo-ad",
      formatFields: { kind: "product", productName: "Flowboard" },
      media: "stock_only",
      useBrand: true,
      brandProfileId: SECOND_PROFILE_ID,
    });
  });

  it("keeps the explainer default without fields and maps the brand choices", () => {
    const request = buildCreateRequest(createJobFormSchema.parse(baseValues()));
    expect(request.options.videoType).toBe("educational-explainer");
    expect(request.options.formatFields).toBeNull();
    expect(brandRequestOptions("default")).toEqual({ useBrand: true, brandProfileId: null });
    expect(brandRequestOptions("none")).toEqual({ useBrand: false, brandProfileId: null });
  });

  it("reports missing fields for the chosen type on the form path", () => {
    const result = createJobFormSchema.safeParse(baseValues({ fieldsKind: "product" }));
    expect(result.error?.issues[0]?.path).toEqual(["formatFields", "product", "productName"]);
  });

  it("round trips the estimate input with the type, media, brand and fields", () => {
    const input = {
      durationSeconds: 30,
      aspects: ["9:16", "16:9"] as const,
      voiceId: null,
      webSearch: "off" as const,
      videoType: "promo-ad",
      media: "auto" as const,
      brand: "none",
      formatFields: readyFormatFields("product", productDraft()),
    };
    const decoded = decodeEstimateSignature(estimateSignature(input));
    expect(decoded).toEqual({ ...input, aspects: ["16:9", "9:16"] });
    expect(buildEstimateRequest(decoded).options).toMatchObject({
      videoType: "promo-ad",
      media: "auto",
      useBrand: false,
      formatFields: { kind: "product" },
    });
    expect(
      buildEstimateRequest({
        durationSeconds: 10,
        aspects: ["16:9"],
        voiceId: null,
        webSearch: "off",
      }).options,
    ).toMatchObject({ useBrand: true, brandProfileId: null });
  });
});

describe("VideoTypePicker", () => {
  it("shows a card per type with presets, needs and a local thumbnail", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <VideoTypePicker
        formats={formatList.items}
        isPending={false}
        isError={false}
        value="educational-explainer"
        onChange={onChange}
        onRetry={vi.fn()}
      />,
    );
    const group = screen.getByRole("group", { name: "Video type" });
    expect(within(group).getAllByRole("radio")).toHaveLength(5);
    expect(screen.getByRole("radio", { name: /Educational explainer/ })).toBeChecked();
    expect(screen.getByText("15, 20 or 30 seconds")).toBeInTheDocument();
    expect(screen.getByText("Needs quotations")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Promo ad/ }));
    expect(onChange).toHaveBeenCalledWith(nth(formatList.items, 1));
    expect(presetsText([30])).toBe("30 seconds");
    expect(safeThumbnail("https://evil.example/x.webp")).toBeNull();
    expect(safeThumbnail("/images/formats/promo-ad.webp")).toBe("/images/formats/promo-ad.webp");
  });

  it("explains a loading failure and offers a retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <VideoTypePicker
        formats={[]}
        isPending={false}
        isError
        value="educational-explainer"
        onChange={vi.fn()}
        onRetry={onRetry}
        error="That video type is not available."
      />,
    );
    expect(screen.getByText(/made as an educational explainer/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
    expect(screen.getByText("That video type is not available.")).toBeInTheDocument();
  });

  it("finds a format and its duration range", () => {
    const promo = findFormat(formatList.items, "promo-ad");
    expect(durationRangeOf(promo)).toEqual({ min: 15, max: 30 });
    expect(findFormat(formatList.items, "missing")).toBeNull();
    expect(durationRangeOf(null)).toBeNull();
  });
});

function FieldsHarness({
  kind,
  onValid,
}: {
  kind: FieldsKind;
  onValid: (values: CreateJobFormValues) => void;
}) {
  const form = useForm<CreateJobFormValues>({
    resolver: zodResolver(createJobFormSchema),
    defaultValues: baseValues({ fieldsKind: kind }),
  });
  return (
    <form
      onSubmit={(event) => {
        void form.handleSubmit(onValid)(event);
      }}
    >
      <FormatFields form={form} kind={kind} serverMessages={["Server says the date is past"]} />
      <button type="submit">Submit</button>
    </form>
  );
}

describe("FormatFields", () => {
  it("collects product details with labelled inputs and shows problems", async () => {
    const user = userEvent.setup();
    const onValid = vi.fn();
    render(<FieldsHarness kind="product" onValid={onValid} />);
    expect(screen.getByRole("heading", { name: "Product details" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(await screen.findAllByText("Enter the product name.")).not.toHaveLength(0);
    expect(screen.getByText("Server says the date is past")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Product name" }), "Flowboard");
    await user.type(screen.getByRole("textbox", { name: "Call to action" }), "Start free");
    await user.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => {
      expect(onValid).toHaveBeenCalled();
    });
    expect(nth(onValid.mock.calls, 0)[0]).toMatchObject({
      formatFields: { product: { productName: "Flowboard", ctaText: "Start free" } },
    });
  });

  it("edits the data table columns and rows", async () => {
    const user = userEvent.setup();
    const onValid = vi.fn();
    render(<FieldsHarness kind="data_table" onValid={onValid} />);
    await user.type(screen.getByRole("textbox", { name: "Column 1 name" }), "Year");
    await user.type(screen.getByRole("textbox", { name: "Column 2 name" }), "Users");
    await user.click(screen.getByRole("button", { name: "Add column" }));
    expect(screen.getByRole("textbox", { name: "Column 3 name" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove column 3" }));
    await user.type(screen.getByRole("textbox", { name: "Row 1, Year" }), "2025");
    await user.type(screen.getByRole("textbox", { name: "Row 1, Users" }), "1200");
    await user.click(screen.getByRole("button", { name: "Add row" }));
    await user.type(screen.getByRole("textbox", { name: "Row 2, Year" }), "2026");
    await user.type(screen.getByRole("textbox", { name: "Row 2, Users" }), "2600");
    await user.type(
      screen.getByRole("textbox", { name: "Where the figures come from" }),
      "Records",
    );
    await user.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => {
      expect(onValid).toHaveBeenCalled();
    });
    const values = nth(onValid.mock.calls, 0)[0] as CreateJobFormValues;
    expect(readyFormatFields("data_table", values.formatFields)).toMatchObject({
      columns: ["Year", "Users"],
      rows: [
        ["2025", "1200"],
        ["2026", "2600"],
      ],
    });
  });

  it("adds and removes quotations and event details", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<FieldsHarness kind="quotes" onValid={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Remove quotation 1" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Add quotation" }));
    expect(screen.getByRole("textbox", { name: "Quotation 2 speaker" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove quotation 2" }));
    expect(screen.queryByRole("textbox", { name: "Quotation 2 speaker" })).not.toBeInTheDocument();
    unmount();
    render(<FieldsHarness kind="event" onValid={vi.fn()} />);
    expect(screen.getByLabelText("Date")).toHaveAttribute("type", "date");
    expect(screen.getByRole("textbox", { name: "Time zone" })).not.toHaveValue("");
    expect(screen.getByRole("textbox", { name: "Place or joining link" })).toBeInTheDocument();
  });

  it("renders nothing for a type without fields", () => {
    const { container } = render(<FieldsHarness kind="none" onValid={vi.fn()} />);
    expect(container.querySelector("section")).toBeNull();
  });
});

describe("BrandSelect", () => {
  it("lists the profiles with the default, a specific profile and no brand", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderWithQuery(<BrandSelect value="default" onChange={onChange} />);
    const select = await screen.findByRole("combobox", { name: "Brand profile" });
    await waitFor(() => {
      expect(select).toBeEnabled();
    });
    expect(
      screen.getByRole("option", { name: "My default brand (Acme Learning)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/colours, fonts, logo, intro and end card of Acme Learning/),
    ).toBeInTheDocument();
    await user.selectOptions(select, "Side project");
    expect(onChange).toHaveBeenCalledWith(SECOND_PROFILE_ID);
    await user.selectOptions(select, "No brand");
    expect(onChange).toHaveBeenCalledWith("none");
    expect(screen.getByRole("link", { name: "Manage brand profiles" })).toHaveAttribute(
      "href",
      "/brand",
    );
  });

  it("invites the user to create a profile when there is none", async () => {
    brandApi.listBrandProfiles.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(
      <BrandSelect
        value="default"
        onChange={vi.fn()}
        error="That brand profile no longer exists."
      />,
    );
    expect(await screen.findByRole("link", { name: "Create a brand profile" })).toBeInTheDocument();
    expect(screen.getByText(/You have no default brand profile/)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("That brand profile no longer exists.");
  });
});

describe("MediaOptionField", () => {
  const switches = { mediaEnabled: true, generationEnabled: true, stockEnabled: true };

  it("offers the three media options with the per image cost", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <MediaOptionField value="auto" onChange={onChange} imageCredits={5} switches={switches} />,
    );
    expect(screen.getByRole("radio", { name: /Stock and generated images/ })).toBeChecked();
    expect(screen.getByText(/Each generated image costs 5 credits/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Stock media only/ }));
    expect(onChange).toHaveBeenCalledWith("stock_only");
  });

  it("explains paused providers and disables media when it is off", () => {
    expect(mediaNotice({ ...switches, generationEnabled: false })).toMatch(/only stock media/);
    expect(mediaNotice({ ...switches, stockEnabled: false })).toMatch(/only generated/);
    expect(
      mediaNotice({ mediaEnabled: true, generationEnabled: false, stockEnabled: false }),
    ).toMatch(/without images/);
    expect(mediaNotice(switches)).toBeNull();
    render(
      <MediaOptionField
        value="none"
        onChange={vi.fn()}
        imageCredits={null}
        switches={{ ...switches, mediaEnabled: false }}
      />,
    );
    expect(screen.getByRole("radio", { name: /Stock media only/ })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /No images/ })).toBeEnabled();
    expect(screen.getByRole("status")).toHaveTextContent(/turned off/);
  });
});

describe("DurationField presets and EstimatePanel media cost", () => {
  it("offers the presets of the chosen type", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <DurationField
        value={20}
        onChange={onChange}
        min={15}
        max={30}
        presets={[15, 20, 30]}
        error="Too long for this type."
      />,
    );
    const group = screen.getByRole("group", { name: "Suggested lengths for this video type" });
    expect(within(group).getByRole("button", { name: "20 s" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(within(group).getByRole("button", { name: "30 s" }));
    expect(onChange).toHaveBeenCalledWith(30);
    expect(screen.getByRole("alert")).toHaveTextContent("Too long for this type.");
  });

  it("states the media credits and waits for the type details", async () => {
    const result = {
      estimate: estimateView({ mediaCredits: 20, generatedImagesReserved: 4, credits: 165 }),
      isPending: false,
      isError: false,
      error: null,
      isSettling: false,
      isWaiting: false,
    };
    const { rerender } = renderWithQuery(<EstimatePanel estimate={result} />);
    expect(
      await screen.findByText(/Includes up to 20 credits for up to 4 generated images/),
    ).toBeInTheDocument();
    rerender(
      <EstimatePanel
        estimate={{ ...result, estimate: undefined, isWaiting: true }}
        waitingMessage="Fill in the details for this video type to see the cost."
      />,
    );
    expect(
      screen.getByText("Fill in the details for this video type to see the cost."),
    ).toBeInTheDocument();
  });
});
