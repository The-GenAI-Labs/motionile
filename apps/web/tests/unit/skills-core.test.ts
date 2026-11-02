import { AxiosHeaders } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  createSkill,
  decodeExportResponse,
  exportSkill,
  getSkillVersion,
  importSkill,
  listSkills,
  rollbackSkill,
  updateSkill,
  validateSkillArchive,
  validateSkillDraft,
} from "@/features/skills/api/skills.api";
import { skillErrorMessage } from "@/features/skills/errors";
import { diffLines, diffSummary, MAX_DIFF_CELLS } from "@/features/skills/lib/line-diff";
import { skillKeys } from "@/features/skills/query-keys";
import {
  archiveProblem,
  emptySkillForm,
  filePathProblem,
  formatBytes,
  reasonText,
  reviewReasonSchema,
  skillFormSchema,
  toSkillDraft,
} from "@/features/skills/schemas/skills.schema";
import { ApiError } from "@/lib/api/api-error";

import {
  SKILL_ID,
  skillDetail,
  systemSkill,
  userSkill,
  validReport,
  versionDetail,
} from "./skills-fixtures";

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));

vi.mock("@/lib/api/client", () => ({ apiClient: client }));

const validForm = {
  ...emptySkillForm,
  name: "kinetic-explainer",
  description: "Shows how to pace short kinetic text scenes.",
  body: "# Kinetic explainer\n\nKeep each term on screen for a beat.",
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("line diff", () => {
  it("marks unchanged, removed and added lines with both line numbers", () => {
    const lines = diffLines("one\ntwo\nthree", "one\n2\nthree\nfour");

    expect(lines.map((line) => [line.kind, line.text, line.oldNumber, line.newNumber])).toEqual([
      ["same", "one", 1, 1],
      ["removed", "two", 2, null],
      ["added", "2", null, 2],
      ["same", "three", 3, 3],
      ["added", "four", null, 4],
    ]);
    expect(diffSummary(lines)).toEqual({ added: 2, removed: 1 });
  });

  it("reports identical text without changes and handles empty sides", () => {
    expect(diffSummary(diffLines("a\nb", "a\nb"))).toEqual({ added: 0, removed: 0 });
    expect(diffLines("", "")).toEqual([]);
    expect(diffSummary(diffLines("", "a\nb"))).toEqual({ added: 2, removed: 0 });
    expect(diffSummary(diffLines("a\nb", ""))).toEqual({ added: 0, removed: 2 });
  });

  it("treats windows line endings like unix ones", () => {
    expect(diffSummary(diffLines("a\r\nb", "a\nb"))).toEqual({ added: 0, removed: 0 });
  });

  it("falls back to replacing the changed middle when the input is too large", () => {
    const width = Math.ceil(Math.sqrt(MAX_DIFF_CELLS)) + 1;
    const before = ["start", ...Array.from({ length: width }, (_, index) => `a${String(index)}`)];
    const after = ["start", ...Array.from({ length: width }, (_, index) => `b${String(index)}`)];

    const summary = diffSummary(diffLines(before.join("\n"), after.join("\n")));

    expect(summary).toEqual({ added: width, removed: width });
  });
});

describe("skill form schema", () => {
  it("accepts a complete skill and trims text", () => {
    const parsed = skillFormSchema.parse({ ...validForm, name: "  kinetic-explainer  " });

    expect(parsed.name).toBe("kinetic-explainer");
  });

  it("rejects names that are not slugs, tags in descriptions and empty bodies", () => {
    for (const name of ["", "Kinetic", "a--b", "-a", "a_b", "x".repeat(65)]) {
      expect(skillFormSchema.safeParse({ ...validForm, name }).success).toBe(false);
    }
    expect(
      skillFormSchema.safeParse({ ...validForm, description: "Use <b>bold</b> text" }).success,
    ).toBe(false);
    expect(skillFormSchema.safeParse({ ...validForm, body: "   " }).success).toBe(false);
  });

  it("requires tokens for a style skill only", () => {
    expect(skillFormSchema.safeParse({ ...validForm, layer: "style" }).success).toBe(false);
    expect(
      skillFormSchema.safeParse({ ...validForm, layer: "style", tokens: "--mo-bg: #101010;" })
        .success,
    ).toBe(true);
  });

  it("checks file paths, duplicates, sizes and the file limit", () => {
    const file = (path: string, content = "text") => ({ path, content });
    const result = (files: ReturnType<typeof file>[], keepFiles: string[] = []) =>
      skillFormSchema.safeParse({ ...validForm, files, keepFiles });

    expect(result([file("notes/pacing.md")]).success).toBe(true);
    expect(result([file("../x.md")]).success).toBe(false);
    expect(result([file("scripts/run.js")]).success).toBe(false);
    expect(result([file("notes/Pacing.md"), file("notes/pacing.MD")]).success).toBe(false);
    expect(result([file("notes/a.md", "x".repeat(1_048_577))]).success).toBe(false);
    expect(
      result(Array.from({ length: 21 }, (_, index) => file(`f${String(index)}.md`))).success,
    ).toBe(false);
    expect(
      result(
        [file("new.md")],
        Array.from({ length: 20 }, (_, index) => `old${String(index)}.md`),
      ).success,
    ).toBe(false);
  });

  it("explains why a path is rejected", () => {
    expect(filePathProblem("scripts/run.js")).toContain("scripts/");
    expect(filePathProblem("logo.png")).toContain("Images arrive through import");
    expect(filePathProblem("SKILL.md")).toContain("SKILL.md");
    expect(filePathProblem("a b.md")).toContain("letters, digits");
    expect(filePathProblem("ok/file.json")).toBeNull();
  });

  it("builds a draft without empty optional fields and without replaced kept files", () => {
    const draft = toSkillDraft({
      ...validForm,
      license: "",
      tokens: "ignored",
      files: [{ path: "notes/a.md", content: "hello" }],
      keepFiles: ["notes/A.md", "notes/b.md"],
    });

    expect(draft).toEqual({
      name: "kinetic-explainer",
      description: validForm.description,
      layer: "domain",
      body: validForm.body,
      files: [{ path: "notes/a.md", content: "hello" }],
      keepFiles: ["notes/b.md"],
    });
    expect(toSkillDraft({ ...validForm, license: "MIT" })).toMatchObject({ license: "MIT" });
    expect(
      toSkillDraft({ ...validForm, layer: "style", tokens: "--mo-bg: #101010;" }),
    ).toMatchObject({ tokens: "--mo-bg: #101010;" });
  });

  it("validates archives before uploading and review reasons before releasing", () => {
    expect(archiveProblem(new File(["x"], "skill.txt"))).toBe("Choose a .zip archive.");
    expect(archiveProblem(new File([], "skill.zip"))).toBe("This archive is empty.");
    expect(archiveProblem(new File([new Uint8Array(5_242_881)], "skill.zip"))).toBe(
      "This archive is larger than 5 MB.",
    );
    expect(archiveProblem(new File(["x"], "skill.ZIP"))).toBeNull();
    expect(reviewReasonSchema.safeParse({ reason: "  " }).success).toBe(false);
    expect(reviewReasonSchema.safeParse({ reason: "x".repeat(1001) }).success).toBe(false);
    expect(reviewReasonSchema.safeParse({ reason: "Checked the text" }).success).toBe(true);
  });

  it("formats sizes and describes scan reasons", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5_242_880)).toBe("5.0 MB");
    expect(reasonText({ code: "exfiltration", source: "rules" })).toContain("link or webhook");
    expect(reasonText({ code: "policy_violence", source: "policy" })).toContain("content policy");
    expect(reasonText({ code: "something_new", source: "rules" })).toContain("safety rule");
  });
});

describe("skills api", () => {
  it("lists skills with the layer filter and parses system summaries", async () => {
    client.get.mockResolvedValue({
      data: { items: [userSkill()], nextCursor: null, system: [systemSkill()] },
    });

    const page = await listSkills({ layer: "visual" }, "cursor-1");

    expect(page.system[0]?.slug).toBe("flow-diagram");
    expect(client.get).toHaveBeenCalledWith(
      "/v1/skills",
      expect.objectContaining({
        params: { layer: "visual", cursor: "cursor-1", limit: 20 },
      }),
    );
  });

  it("rejects responses that do not match the contract", async () => {
    client.get.mockResolvedValue({ data: { items: [{ id: "x" }], system: [] } });

    await expect(listSkills({})).rejects.toThrow();
  });

  it("creates, updates and rolls back through the validated endpoints", async () => {
    const draft = toSkillDraft(validForm);
    client.post.mockResolvedValue({ data: skillDetail() });
    client.put.mockResolvedValue({ data: skillDetail() });

    await createSkill(draft);
    await updateSkill(SKILL_ID, draft);
    await rollbackSkill(SKILL_ID, 1);

    expect(client.post).toHaveBeenNthCalledWith(1, "/v1/skills", draft, { authenticated: true });
    expect(client.put).toHaveBeenCalledWith(`/v1/skills/${SKILL_ID}`, draft, {
      authenticated: true,
    });
    expect(client.post).toHaveBeenNthCalledWith(
      2,
      `/v1/skills/${SKILL_ID}/rollback`,
      { version: 1 },
      { authenticated: true },
    );
  });

  it("refuses ids and drafts that cannot be valid before calling the server", async () => {
    await expect(getSkillVersion("not-an-id", 1)).rejects.toThrow();
    await expect(validateSkillDraft({ ...toSkillDraft(validForm), body: "" })).rejects.toThrow();
    expect(client.get).not.toHaveBeenCalled();
    expect(client.post).not.toHaveBeenCalled();
  });

  it("parses the validation report of a draft", async () => {
    client.post.mockResolvedValue({ data: validReport });

    const report = await validateSkillDraft(toSkillDraft(validForm));

    expect(report.warnings[0]?.code).toBe("key_ignored");
    expect(client.post).toHaveBeenCalledWith(
      "/v1/skills/validate/draft",
      expect.objectContaining({ name: "kinetic-explainer" }),
      { authenticated: true },
    );
  });

  it("uploads archives as multipart and reports progress as a fraction", async () => {
    client.post.mockResolvedValue({ data: validReport });
    const onProgress = vi.fn();
    const file = new File(["zip"], "skill.zip", { type: "application/zip" });

    await validateSkillArchive({ file, onProgress });

    const [url, body, config] = client.post.mock.calls[0] as [
      string,
      FormData,
      { onUploadProgress: (event: { loaded: number; total?: number }) => void; headers: object },
    ];
    expect(url).toBe("/v1/skills/validate");
    expect(body.get("file")).toBeInstanceOf(File);
    expect(config.headers).toEqual({ "Content-Type": "multipart/form-data" });
    config.onUploadProgress({ loaded: 1, total: 4 });
    config.onUploadProgress({ loaded: 5, total: 4 });
    config.onUploadProgress({ loaded: 1 });
    expect(onProgress.mock.calls).toEqual([[0.25], [1]]);
  });

  it("imports an archive and returns the skill with its warnings", async () => {
    client.post.mockResolvedValue({
      data: { skill: skillDetail(), warnings: validReport.warnings },
    });

    const result = await importSkill({ file: new File(["zip"], "skill.zip") });

    expect(result.skill.id).toBe(SKILL_ID);
    expect(client.post.mock.calls[0]?.[0]).toBe("/v1/skills/import");
  });

  it("parses a version with its files", async () => {
    client.get.mockResolvedValue({ data: versionDetail() });

    const version = await getSkillVersion(SKILL_ID, 2);

    expect(version.files[0]?.path).toBe("examples/pacing.md");
    expect(client.get.mock.calls[0]?.[0]).toBe(`/v1/skills/${SKILL_ID}/versions/2`);
  });
});

describe("skill export", () => {
  it("returns the archive as a blob named after the skill", async () => {
    const bytes = new TextEncoder().encode("PK-zip").buffer;
    client.get.mockResolvedValue({ data: bytes });

    const exported = await exportSkill(SKILL_ID, "kinetic-explainer", 2);

    expect(exported.filename).toBe("kinetic-explainer.zip");
    expect(exported.blob.type).toBe("application/zip");
    expect(exported.blob.size).toBe(6);
    expect(client.get).toHaveBeenCalledWith(
      `/v1/skills/${SKILL_ID}/export`,
      expect.objectContaining({ responseType: "arraybuffer", params: { version: 2 } }),
    );
  });

  it("fails when the server does not answer with an archive", async () => {
    client.get.mockResolvedValue({ data: { detail: "nope" } });

    await expect(exportSkill(SKILL_ID, "kinetic-explainer")).rejects.toThrow(
      "The export did not return an archive.",
    );
  });

  it("decodes problem responses so errors keep their codes", () => {
    const problem = new TextEncoder().encode(
      JSON.stringify({ code: "skill_version_not_passed", title: "x", status: 409 }),
    ).buffer;
    const json = AxiosHeaders.from({ "content-type": "application/problem+json" });
    const zip = AxiosHeaders.from({ "content-type": "application/zip" });

    expect(decodeExportResponse(problem, json)).toMatchObject({
      code: "skill_version_not_passed",
    });
    expect(decodeExportResponse(problem, zip)).toBe(problem);
    expect(decodeExportResponse("text", zip)).toBe("text");
    expect(decodeExportResponse(new TextEncoder().encode("not json").buffer, json)).toBe(
      "not json",
    );
  });
});

describe("skill errors and keys", () => {
  const problem = (code: string, status: number) =>
    new ApiError({ kind: "http", status, code, title: code, detail: null });

  it("maps problem codes to guidance", () => {
    expect(skillErrorMessage(problem("skill_slug_taken", 409))).toContain("already have a skill");
    expect(skillErrorMessage(problem("skill_limit_reached", 409))).toContain("Delete one");
    expect(skillErrorMessage(problem("skill_version_not_passed", 409))).toContain("passed");
    expect(skillErrorMessage(problem("payload_too_large", 413))).toContain("5 MB");
    expect(skillErrorMessage(problem("unknown_code", 500))).toContain("Something went wrong");
  });

  it("builds nested query keys", () => {
    expect(skillKeys.detail(SKILL_ID)).toEqual(["skills", "detail", SKILL_ID]);
    expect(skillKeys.version(SKILL_ID, 2)).toEqual(["skills", "version", SKILL_ID, 2]);
    expect(skillKeys.list({ layer: "style" })[0]).toBe("skills");
  });
});
