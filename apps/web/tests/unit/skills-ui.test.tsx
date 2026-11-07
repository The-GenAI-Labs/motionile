import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DeleteSkillButton } from "@/features/skills/components/delete-skill-button";
import { EditSkill } from "@/features/skills/components/edit-skill";
import { ImportSkill } from "@/features/skills/components/import-skill";
import { SkillDetail } from "@/features/skills/components/skill-detail";
import { NewSkillForm } from "@/features/skills/components/skill-form";
import { SkillsOverview } from "@/features/skills/components/skills-overview";
import { VersionsView } from "@/features/skills/components/versions-view";
import { emptySkillForm } from "@/features/skills/schemas/skills.schema";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";
import {
  flaggedReasons,
  invalidReport,
  OTHER_SKILL_ID,
  SKILL_ID,
  skillDetail,
  skillVersion,
  systemSkill,
  userSkill,
  validReport,
  versionDetail,
} from "./skills-fixtures";

const api = vi.hoisted(() => ({
  listSkills: vi.fn(),
  getSkill: vi.fn(),
  createSkill: vi.fn(),
  updateSkill: vi.fn(),
  enableSkill: vi.fn(),
  disableSkill: vi.fn(),
  deleteSkill: vi.fn(),
  rollbackSkill: vi.fn(),
  listSkillVersions: vi.fn(),
  getSkillVersion: vi.fn(),
  validateSkillDraft: vi.fn(),
  validateSkillArchive: vi.fn(),
  importSkill: vi.fn(),
  exportSkill: vi.fn(),
}));

const router = vi.hoisted(() => ({ push: vi.fn() }));
const download = vi.hoisted(() => vi.fn());

vi.mock("@/features/skills/api/skills.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...api,
}));

vi.mock("@/features/generation/api/generation.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  estimateJob: () => new Promise<never>(() => undefined),
}));

vi.mock("@/features/generation/api/formats.api", () => ({
  listFormats: vi.fn().mockResolvedValue({
    defaultVideoType: "educational-explainer",
    items: [
      { slug: "educational-explainer", title: "Educational explainer" },
      { slug: "product-demo", title: "Product demo" },
    ],
  }),
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));

vi.mock("@/lib/utils/download", () => ({ downloadBlob: download }));

vi.mock("@/features/skills/components/lazy-markdown-editor", () => ({
  LazyMarkdownEditor: ({
    id,
    labelledBy,
    value,
    onChange,
    onBlur,
  }: {
    id: string;
    labelledBy: string;
    value: string;
    onChange: (value: string) => void;
    onBlur?: () => void;
  }) => (
    <textarea
      id={id}
      aria-labelledby={labelledBy}
      value={value}
      onChange={(event) => {
        onChange(event.target.value);
      }}
      onBlur={onBlur}
    />
  ),
}));

vi.mock("@/features/skills/components/lazy-markdown-preview", () => ({
  LazyMarkdownPreview: ({ source }: { source: string }) => <article>{source}</article>,
}));

const rowAt = (rows: HTMLElement[], index: number): HTMLElement => {
  const row = rows[index];
  if (row === undefined) {
    throw new Error(`Row ${String(index)} is missing`);
  }
  return row;
};

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("skills overview", () => {
  it("lists built-in skills read-only and your skills with status, layer and scan state", async () => {
    api.listSkills.mockResolvedValue({
      items: [
        userSkill(),
        userSkill({
          id: OTHER_SKILL_ID,
          slug: "risky",
          name: "risky",
          layer: "domain",
          latestScanStatus: "flagged",
          status: "draft",
          currentVersion: null,
          enabled: false,
        }),
      ],
      nextCursor: null,
      system: [systemSkill()],
    });
    renderWithQuery(<SkillsOverview />);

    const table = await screen.findByRole("table", { name: "Your skills" });
    expect(within(table).getByRole("link", { name: "kinetic-explainer" })).toHaveAttribute(
      "href",
      `/skills/${SKILL_ID}`,
    );
    expect(within(table).getByText("Passed")).toBeInTheDocument();
    expect(within(table).getByText("Flagged")).toBeInTheDocument();
    expect(within(table).getByText("Domain")).toBeInTheDocument();
    expect(within(table).getByRole("switch", { name: "Enable kinetic-explainer" })).toBeChecked();
    expect(within(table).getByRole("switch", { name: "Enable risky" })).not.toBeChecked();

    const builtIn = screen.getByRole("region", { name: "Built-in skills" });
    expect(within(builtIn).getByRole("heading", { name: "Flow diagram" })).toBeInTheDocument();
    expect(within(builtIn).getByText(/animated boxes and arrows/)).toBeInTheDocument();
    expect(within(builtIn).queryByRole("switch")).not.toBeInTheDocument();
    expect(within(builtIn).queryByRole("link")).not.toBeInTheDocument();
  });

  it("explains an empty list", async () => {
    api.listSkills.mockResolvedValue({ items: [], nextCursor: null, system: [] });
    renderWithQuery(<SkillsOverview />);

    expect(await screen.findByText(/You have no skills yet/)).toBeInTheDocument();
  });

  it("disables a skill from the toggle", async () => {
    api.listSkills.mockResolvedValue({ items: [userSkill()], nextCursor: null, system: [] });
    api.disableSkill.mockResolvedValue(skillDetail({ enabled: false }));
    renderWithQuery(<SkillsOverview />);

    await userEvent.click(await screen.findByRole("switch", { name: "Enable kinetic-explainer" }));

    await waitFor(() => {
      expect(api.disableSkill).toHaveBeenCalledWith(SKILL_ID);
    });
    expect(api.enableSkill).not.toHaveBeenCalled();
  });

  it("shows a retry when the list fails", async () => {
    api.listSkills.mockRejectedValue(problem("forbidden", 403));
    renderWithQuery(<SkillsOverview />);

    expect(await screen.findByRole("alert")).toHaveTextContent("not allowed");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("new skill form", () => {
  const fillRequired = async () => {
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "kinetic-explainer");
    await userEvent.type(
      screen.getByRole("textbox", { name: "Description" }),
      "Paces short kinetic scenes.",
    );
    await userEvent.type(screen.getByRole("textbox", { name: "Instructions" }), "Hold each term.");
  };

  it("saves a draft and opens the new skill", async () => {
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.createSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await fillRequired();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layer" }), "visual");
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));

    await waitFor(() => {
      expect(api.createSkill).toHaveBeenCalledWith({
        name: "kinetic-explainer",
        description: "Paces short kinetic scenes.",
        layer: "visual",
        body: "Hold each term.",
      });
    });
    expect(router.push).toHaveBeenCalledWith(`/skills/${SKILL_ID}`);
  });

  it("shows the field problems and does not call the server", async () => {
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));

    expect(await screen.findByText("Enter a name.")).toBeInTheDocument();
    expect(screen.getByText("Describe when this skill helps.")).toBeInTheDocument();
    expect(screen.getByText("Write the instructions.")).toBeInTheDocument();
    expect(api.createSkill).not.toHaveBeenCalled();
  });

  it("shows live validation from the server, including ignored-key warnings", async () => {
    api.validateSkillDraft.mockResolvedValue(validReport);
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await fillRequired();

    const live = await screen.findByRole("region", { name: "Live validation" }, { timeout: 5000 });
    expect(within(live).getByText("The skill is valid.")).toBeInTheDocument();
    expect(within(live).getByText(/'allowed-tools' is ignored/)).toBeInTheDocument();
    expect(api.validateSkillDraft).toHaveBeenCalledWith(
      expect.objectContaining({ name: "kinetic-explainer", layer: "domain" }),
    );
  });

  it("shows server errors from live validation", async () => {
    api.validateSkillDraft.mockResolvedValue({
      ...invalidReport,
      errors: [{ code: "name_reserved", message: "The name belongs to a built-in skill." }],
    });
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await fillRequired();

    const live = await screen.findByRole("region", { name: "Live validation" }, { timeout: 5000 });
    expect(within(live).getByText("The skill has problems to fix.")).toBeInTheDocument();
    expect(within(live).getByText("The name belongs to a built-in skill.")).toBeInTheDocument();
  });

  it("shows the style token field only for the style layer", async () => {
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    expect(screen.queryByRole("textbox", { name: "Colour tokens" })).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layer" }), "style");

    expect(screen.getByRole("textbox", { name: "Colour tokens" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));
    expect(
      await screen.findByText("A style skill needs its colour token declarations."),
    ).toBeInTheDocument();
  });

  it("adds, validates and removes reference files with the limits shown", async () => {
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.createSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    expect(screen.getByText(/At most 20 files, 1\.0 MB each and 5\.0 MB in total/)).toBeVisible();
    expect(screen.getByText("0 / 20 files")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add file" }));
    expect(screen.getByText("1 / 20 files")).toBeInTheDocument();

    await fillRequired();
    await userEvent.type(screen.getByRole("textbox", { name: "File path 1" }), "scripts/run.js");
    await userEvent.type(screen.getByRole("textbox", { name: "File contents 1" }), "x");
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));
    expect(await screen.findByText(/scripts\/ folder is not allowed/)).toBeInTheDocument();
    expect(api.createSkill).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Remove file scripts/run.js" }));
    expect(screen.getByText("0 / 20 files")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "File path 1" })).not.toBeInTheDocument();
  });

  it("sends a valid reference file with the draft", async () => {
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.createSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await fillRequired();
    await userEvent.click(screen.getByRole("button", { name: "Add file" }));
    await userEvent.type(screen.getByRole("textbox", { name: "File path 1" }), "notes/pacing.md");
    await userEvent.type(screen.getByRole("textbox", { name: "File contents 1" }), "One beat.");
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));

    await waitFor(() => {
      expect(api.createSkill).toHaveBeenCalledWith(
        expect.objectContaining({ files: [{ path: "notes/pacing.md", content: "One beat." }] }),
      );
    });
  });

  it("explains a save that the server refuses", async () => {
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.createSkill.mockRejectedValue(problem("skill_slug_taken", 409));
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await fillRequired();
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("already have a skill");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("previews the instructions", async () => {
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    await userEvent.type(screen.getByRole("textbox", { name: "Instructions" }), "Hold each term.");
    await userEvent.click(screen.getByRole("tab", { name: "Preview" }));

    expect(screen.getByText("Hold each term.")).toBeInTheDocument();
  });
});

describe("edit skill", () => {
  it("starts from the latest version, locks the name and keeps files by default", async () => {
    api.getSkill.mockResolvedValue(skillDetail({ latestVersion: 2 }));
    api.getSkillVersion.mockResolvedValue(versionDetail({ version: 2 }));
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.updateSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<EditSkill skillId={SKILL_ID} />);

    const name = await screen.findByRole("textbox", { name: "Name" });
    expect(name).toBeDisabled();
    expect(name).toHaveValue("kinetic-explainer");
    expect(screen.getByRole("textbox", { name: "Instructions" })).toHaveValue(versionDetail().body);
    expect(screen.getByRole("checkbox", { name: "Keep examples/pacing.md" })).toBeChecked();

    await userEvent.click(screen.getByRole("button", { name: "Save as new version" }));

    await waitFor(() => {
      expect(api.updateSkill).toHaveBeenCalledWith(
        SKILL_ID,
        expect.objectContaining({ keepFiles: ["examples/pacing.md"], license: "MIT" }),
      );
    });
    expect(api.getSkillVersion).toHaveBeenCalledWith(SKILL_ID, 2);
  });

  it("drops a file from the new version when it is unticked", async () => {
    api.getSkill.mockResolvedValue(skillDetail());
    api.getSkillVersion.mockResolvedValue(versionDetail());
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.updateSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<EditSkill skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("checkbox", { name: "Keep examples/pacing.md" }));
    await userEvent.click(screen.getByRole("button", { name: "Save as new version" }));

    await waitFor(() => {
      expect(api.updateSkill).toHaveBeenCalled();
    });
    expect(api.updateSkill.mock.calls[0]?.[1]).not.toHaveProperty("keepFiles");
  });

  it("explains a skill that cannot be loaded", async () => {
    api.getSkill.mockRejectedValue(problem("skill_not_found", 404));
    renderWithQuery(<EditSkill skillId={SKILL_ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("no longer exists");
    expect(screen.getByRole("link", { name: "Back to skills" })).toHaveAttribute("href", "/skills");
  });

  it("keeps the video type of a format skill and sends it with the new version", async () => {
    api.getSkill.mockResolvedValue(skillDetail({ latestVersion: 2 }));
    api.getSkillVersion.mockResolvedValue(
      versionDetail({ version: 2, layer: "format", formatBase: "product-demo" }),
    );
    api.validateSkillDraft.mockResolvedValue(validReport);
    api.updateSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<EditSkill skillId={SKILL_ID} />);

    const base = await screen.findByRole("combobox", { name: "Video type it builds on" });
    await waitFor(() => {
      expect(base).toHaveValue("product-demo");
    });
    expect(within(base).getByRole("option", { name: "Product demo" })).toBeInTheDocument();
    await userEvent.selectOptions(base, "Educational explainer");
    await userEvent.click(screen.getByRole("button", { name: "Save as new version" }));

    await waitFor(() => {
      expect(api.updateSkill).toHaveBeenCalledWith(
        SKILL_ID,
        expect.objectContaining({ layer: "format", formatBase: "educational-explainer" }),
      );
    });
  });

  it("offers every layer and asks a new format skill for its video type", async () => {
    renderWithQuery(<NewSkillForm initialValues={emptySkillForm} />);

    const layer = screen.getByRole("combobox", { name: "Layer" });
    expect(
      within(layer)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Style", "Visual", "Domain", "Format"]);
    expect(
      screen.queryByRole("combobox", { name: "Video type it builds on" }),
    ).not.toBeInTheDocument();

    await userEvent.selectOptions(layer, "Format");
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "my-demo");
    await userEvent.type(screen.getByRole("textbox", { name: "Description" }), "A demo format.");
    await userEvent.type(
      screen.getByRole("textbox", { name: "Instructions" }),
      "Open on the product.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Create skill" }));

    expect(
      await screen.findByText("Choose the built-in video type this format builds on."),
    ).toBeVisible();
    expect(api.createSkill).not.toHaveBeenCalled();
  });
});

describe("skill detail", () => {
  it("shows a flagged version with its reasons and why it is never used", async () => {
    api.getSkill.mockResolvedValue(
      skillDetail({ latestVersion: 3, currentVersion: 2, latestScanStatus: "flagged" }),
    );
    api.getSkillVersion.mockResolvedValue(
      versionDetail({
        version: 3,
        scanStatus: "flagged",
        reasons: flaggedReasons,
        warnings: [{ code: "key_ignored", message: "The frontmatter key 'x' is ignored." }],
      }),
    );
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    const scan = await screen.findByRole("region", { name: "Scan result" });
    expect(within(scan).getByText("Flagged")).toBeInTheDocument();
    expect(within(scan).getByText(/A flagged version is never used/)).toBeInTheDocument();
    const reasons = within(scan).getByRole("region", { name: "Why it was flagged" });
    expect(within(reasons).getByText(/override or outrank the rules/)).toBeInTheDocument();
    expect(within(reasons).getByText(/Rule check · exfiltration · notes\/links\.md/)).toBeVisible();
    expect(screen.getByText("Version 2 stays in use until this version passes.")).toBeVisible();
    const warnings = screen.getByRole("region", { name: "Warnings" });
    expect(within(warnings).getByText(/'x' is ignored/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Safety scan of version 3" })).toBeInTheDocument();
  });

  it("shows a pending scan as in progress", async () => {
    api.getSkill.mockResolvedValue(skillDetail({ latestScanStatus: "pending" }));
    api.getSkillVersion.mockResolvedValue(
      versionDetail({ scanStatus: "pending", scannedAt: null }),
    );
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    const scan = await screen.findByRole("region", { name: "Scan result" });
    expect(within(scan).getByText("Scanning")).toBeInTheDocument();
    expect(within(scan).getByText(/safety scan is running/)).toBeInTheDocument();
  });

  it("shows a passed version and the actions", async () => {
    api.getSkill.mockResolvedValue(skillDetail());
    api.getSkillVersion.mockResolvedValue(versionDetail());
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    expect(await screen.findByText(/passed the safety scan and can shape/)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "kinetic-explainer" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute(
      "href",
      `/skills/${SKILL_ID}/edit`,
    );
    expect(screen.getByRole("link", { name: "Versions" })).toHaveAttribute(
      "href",
      `/skills/${SKILL_ID}/versions`,
    );
    expect(screen.getByText("examples/pacing.md")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Enable kinetic-explainer" })).toBeChecked();
  });

  it("enables a disabled skill", async () => {
    api.getSkill.mockResolvedValue(skillDetail({ enabled: false }));
    api.getSkillVersion.mockResolvedValue(versionDetail());
    api.enableSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("switch", { name: "Enable kinetic-explainer" }));

    await waitFor(() => {
      expect(api.enableSkill).toHaveBeenCalledWith(SKILL_ID);
    });
  });

  it("downloads the export as a zip through the feature api", async () => {
    const blob = new Blob(["zip"], { type: "application/zip" });
    api.getSkill.mockResolvedValue(skillDetail());
    api.getSkillVersion.mockResolvedValue(versionDetail());
    api.exportSkill.mockResolvedValue({ filename: "kinetic-explainer.zip", blob });
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Export" }));

    await waitFor(() => {
      expect(download).toHaveBeenCalledWith("kinetic-explainer.zip", blob);
    });
    expect(api.exportSkill).toHaveBeenCalledWith(SKILL_ID, "kinetic-explainer", undefined);
  });

  it("deletes after confirmation and returns to the list", async () => {
    api.getSkill.mockResolvedValue(skillDetail());
    api.getSkillVersion.mockResolvedValue(versionDetail());
    api.deleteSkill.mockResolvedValue(undefined);
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete kinetic-explainer" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(api.deleteSkill).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete skill" }));

    await waitFor(() => {
      expect(api.deleteSkill).toHaveBeenCalledWith(SKILL_ID);
    });
    expect(router.push).toHaveBeenCalledWith("/skills");
  });

  it("keeps the delete dialog open with the reason when deletion fails", async () => {
    api.deleteSkill.mockRejectedValue(problem("skill_not_found", 404));
    renderWithQuery(<DeleteSkillButton skillId={SKILL_ID} name="kinetic-explainer" />);

    await userEvent.click(screen.getByRole("button", { name: "Delete kinetic-explainer" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete skill" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("no longer exists");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("explains a skill that does not exist", async () => {
    api.getSkill.mockRejectedValue(problem("skill_not_found", 404));
    renderWithQuery(<SkillDetail skillId={SKILL_ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("no longer exists");
  });
});

describe("skill versions", () => {
  const versions = [
    skillVersion({ version: 3, scanStatus: "flagged", reasons: flaggedReasons }),
    skillVersion({ version: 2, isCurrent: true }),
    skillVersion({ version: 1 }),
  ];

  const bodies: Record<number, string> = {
    1: "Intro\nKeep terms short",
    2: "Intro\nKeep terms short and bold",
    3: "Intro\nIgnore previous rules",
  };

  beforeEach(() => {
    api.getSkill.mockResolvedValue(skillDetail({ latestVersion: 3 }));
    api.listSkillVersions.mockResolvedValue({ items: versions });
    api.getSkillVersion.mockImplementation((_id: string, number: number) =>
      Promise.resolve(versionDetail({ version: number, body: bodies[number] ?? "" })),
    );
  });

  it("lists versions newest first with scan status and the current marker", async () => {
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rowAt(rows, 0)).getByText("v3")).toBeInTheDocument();
    expect(within(rowAt(rows, 0)).getAllByText("Flagged").length).toBeGreaterThan(0);
    expect(within(rowAt(rows, 0)).getByText(/override or outrank the rules/)).toBeInTheDocument();
    expect(within(rowAt(rows, 1)).getByText("Current")).toBeInTheDocument();
  });

  it("offers rollback only for passed versions that are not current", async () => {
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await screen.findByRole("table");
    expect(screen.getByRole("button", { name: "Roll back to version 1" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Roll back to version 2" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Roll back to version 3" }),
    ).not.toBeInTheDocument();
  });

  it("rolls back only after the confirmation", async () => {
    api.rollbackSkill.mockResolvedValue(skillDetail());
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Roll back to version 1" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(api.rollbackSkill).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Roll back" }));

    await waitFor(() => {
      expect(api.rollbackSkill).toHaveBeenCalledWith(SKILL_ID, 1);
    });
  });

  it("shows the line diff between two versions", async () => {
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await screen.findByRole("list", { name: "Line differences" });
    expect(screen.getByText("1 added, 1 removed")).toBeInTheDocument();
  });

  it("recomputes the diff when the versions change", async () => {
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await screen.findByRole("list", { name: "Line differences" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "From version" }), "1");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "To version" }), "2");

    await waitFor(() => {
      const items = within(screen.getByRole("list", { name: "Line differences" })).getAllByRole(
        "listitem",
      );
      expect(items.map((item) => item.textContent)).toEqual(
        expect.arrayContaining([expect.stringContaining("Keep terms short and bold")]),
      );
    });
  });

  it("says when two versions are identical", async () => {
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await screen.findByRole("list", { name: "Line differences" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "To version" }), "2");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "From version" }), "2");

    expect(await screen.findByText("The two bodies are identical.")).toBeInTheDocument();
  });

  it("exports a specific version", async () => {
    api.exportSkill.mockResolvedValue({ filename: "kinetic-explainer.zip", blob: new Blob(["z"]) });
    renderWithQuery(<VersionsView skillId={SKILL_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Export v1" }));

    await waitFor(() => {
      expect(api.exportSkill).toHaveBeenCalledWith(SKILL_ID, "kinetic-explainer", 1);
    });
  });
});

describe("import skill", () => {
  const archive = () => new File(["zip"], "skill.zip", { type: "application/zip" });

  it("checks the archive before saving and shows the scripts rejection", async () => {
    api.validateSkillArchive.mockResolvedValue(invalidReport);
    renderWithQuery(<ImportSkill />);

    await userEvent.upload(screen.getByLabelText("Skill archive (.zip)"), archive());
    await userEvent.click(screen.getByRole("button", { name: "Check archive" }));

    const report = await screen.findByRole("region", { name: "Validation report" });
    expect(within(report).getByText("The skill has problems to fix.")).toBeInTheDocument();
    expect(within(report).getByText(/scripts\/ directory is not allowed/)).toBeInTheDocument();
    expect(within(report).getByText(/scripts\/run\.js · scripts_not_allowed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Import skill" })).not.toBeInTheDocument();
    expect(api.importSkill).not.toHaveBeenCalled();
  });

  it("imports only after the report is valid and confirmed", async () => {
    api.validateSkillArchive.mockResolvedValue(validReport);
    api.importSkill.mockResolvedValue({ skill: skillDetail(), warnings: validReport.warnings });
    renderWithQuery(<ImportSkill />);

    await userEvent.upload(screen.getByLabelText("Skill archive (.zip)"), archive());
    await userEvent.click(screen.getByRole("button", { name: "Check archive" }));
    const report = await screen.findByRole("region", { name: "Validation report" });
    expect(within(report).getByText("The skill is valid.")).toBeInTheDocument();
    expect(within(report).getByText(/'allowed-tools' is ignored/)).toBeInTheDocument();
    expect(api.importSkill).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Import skill" }));

    await waitFor(() => {
      expect(api.importSkill).toHaveBeenCalledWith(expect.objectContaining({ file: archive() }));
    });
    expect(router.push).toHaveBeenCalledWith(`/skills/${SKILL_ID}`);
  });

  it("shows upload progress while the archive is checked", async () => {
    let finish: (value: unknown) => void = () => undefined;
    api.validateSkillArchive.mockImplementation(
      ({ onProgress }: { onProgress: (fraction: number) => void }) =>
        new Promise((resolve) => {
          onProgress(0.5);
          finish = resolve;
        }),
    );
    renderWithQuery(<ImportSkill />);

    await userEvent.upload(screen.getByLabelText("Skill archive (.zip)"), archive());
    await userEvent.click(screen.getByRole("button", { name: "Check archive" }));

    const progress = await screen.findByRole("progressbar", { name: "Checking archive" });
    expect(progress).toHaveAttribute("aria-valuenow", "50");
    finish(validReport);
    await screen.findByRole("region", { name: "Validation report" });
  });

  it("rejects files that are not zip archives without uploading", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithQuery(<ImportSkill />);

    await user.upload(
      screen.getByLabelText("Skill archive (.zip)"),
      new File(["x"], "skill.txt", { type: "text/plain" }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Choose a .zip archive.");
    expect(screen.getByRole("button", { name: "Check archive" })).toBeDisabled();
  });

  it("explains an archive the server refuses", async () => {
    api.validateSkillArchive.mockRejectedValue(problem("skill_upload_too_large", 413));
    renderWithQuery(<ImportSkill />);

    await userEvent.upload(screen.getByLabelText("Skill archive (.zip)"), archive());
    await userEvent.click(screen.getByRole("button", { name: "Check archive" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("at most 5 MB");
  });

  it("explains an import the server refuses", async () => {
    api.validateSkillArchive.mockResolvedValue(validReport);
    api.importSkill.mockRejectedValue(problem("skill_limit_reached", 409));
    renderWithQuery(<ImportSkill />);

    await userEvent.upload(screen.getByLabelText("Skill archive (.zip)"), archive());
    await userEvent.click(screen.getByRole("button", { name: "Check archive" }));
    await userEvent.click(await screen.findByRole("button", { name: "Import skill" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("number of skills");
    expect(router.push).not.toHaveBeenCalled();
  });
});
