import { zSkillLayer } from "@motionile/api-contract";
import { z } from "zod";

import type {
  DraftFile,
  ScanReason,
  ScanStatus,
  SkillDraft,
  SkillLayer,
} from "@/features/skills/types/skills.types";

export const SKILLS_PAGE_SIZE = 20;
export const SKILL_NAME_MAX = 64;
export const SKILL_DESCRIPTION_MAX = 1024;
export const SKILL_LICENSE_MAX = 200;
export const SKILL_TOKENS_MAX = 2000;
export const SKILL_BODY_MAX = 40000;
export const SKILL_MAX_FILES = 20;
export const SKILL_MAX_FILE_BYTES = 1_048_576;
export const SKILL_MAX_TOTAL_BYTES = 5_242_880;
export const SKILL_MAX_ARCHIVE_ENTRIES = 100;
export const SKILL_FILE_PATH_MAX = 255;
export const SKILL_MAIN_FILE = "SKILL.md";
export const SKILL_SCRIPTS_DIRECTORY = "scripts";
export const VALIDATION_DEBOUNCE_MS = 700;
export const SCAN_POLL_INTERVAL_MS = 4_000;
export const REVIEW_REASON_MAX = 1000;
export const FLAGGED_PAGE_SIZE = 20;

export const editableSkillLayers = [
  "style",
  "visual",
  "domain",
] as const satisfies readonly SkillLayer[];

export const FORMAT_SKILL_IMPORT_MESSAGE =
  "Format skills name the built-in video type they build on in their frontmatter, which this editor cannot change yet. Import a skill file to create a format skill.";

export const isEditableLayer = (layer: SkillLayer): boolean =>
  (editableSkillLayers as readonly SkillLayer[]).includes(layer);

export const skillSlugPattern = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const filePathSegmentPattern = /^[A-Za-z0-9._-]+$/;
const markupPattern = /<\/?[A-Za-z][^>]*>/;

export const textFileExtensions = ["md", "html", "css", "svg", "json", "js", "mjs"] as const;
export const imageFileExtensions = ["png", "jpg", "jpeg", "webp"] as const;

export const textFileAccept = textFileExtensions.map((extension) => `.${extension}`).join(",");
export const allowedFileTypesLabel = textFileExtensions
  .map((extension) => `.${extension}`)
  .join(", ");

export const layerLabels = {
  style: "Style",
  visual: "Visual",
  domain: "Domain",
  format: "Format",
} as const satisfies Record<SkillLayer, string>;

export const layerHints = {
  style: "A colour palette. Needs token declarations. One style skill per video.",
  visual: "A presentation technique. Up to three visual skills per video.",
  domain: "Subject knowledge or tone. Up to two domain skills per video.",
  format:
    "The structure of a video type, built on one of the built-in types. One format skill per video.",
} as const satisfies Record<SkillLayer, string>;

export const scanStatusLabels = {
  pending: "Scanning",
  passed: "Passed",
  flagged: "Flagged",
} as const satisfies Record<ScanStatus, string>;

export const scanStatusGuidance = {
  pending: "The safety scan is running. It usually finishes within a minute.",
  passed: "This version passed the safety scan and can shape your videos.",
  flagged:
    "This version did not pass the safety scan. A flagged version is never used in a video; your previous passed version stays in use.",
} as const satisfies Record<ScanStatus, string>;

export const reasonGuidance: Readonly<Record<string, string>> = {
  override_system: "It tries to override or outrank the rules Motionile follows.",
  reveal_prompt: "It asks the model to reveal its instructions.",
  role_change: "It tries to change the role the model plays.",
  policy_change: "It tries to change safety or content policy.",
  render_contract: "It tries to change what a rendered video is allowed to do.",
  tool_instruction: "It tells the model to call tools, which skills cannot do.",
  exfiltration: "It contains a link or webhook that could send data elsewhere.",
  hidden_text: "It hides text from readers, for example with invisible characters.",
  delimiter_tag: "It imitates the markers Motionile uses to separate data from instructions.",
  chat_template: "It imitates a chat template to impersonate another speaker.",
  encoded_payload: "It carries an encoded block of text that hides its content.",
  ai_directive: "It addresses the AI directly with instructions.",
  script_content: "A reference script makes network calls or evaluates code.",
  hidden_instruction: "It hides an instruction meant for the model rather than for the video.",
  harmful_content: "It asks for content that Motionile does not produce.",
};

export const reasonSourceLabels: Readonly<Record<string, string>> = {
  rules: "Rule check",
  classifier: "Model review",
  policy: "Content policy",
  override: "Admin override",
};

export const reasonText = (reason: ScanReason): string =>
  reasonGuidance[reason.code] ??
  (reason.code.startsWith("policy_")
    ? "It does not meet the content policy."
    : "It matched a safety rule.");

export const reasonSourceLabel = (source: string): string => reasonSourceLabels[source] ?? source;

export const utf8Length = (text: string): number => new TextEncoder().encode(text).length;

const extensionOf = (path: string): string => {
  const name = path.slice(path.lastIndexOf("/") + 1);
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot + 1).toLowerCase();
};

export const isEditableTextPath = (path: string): boolean =>
  (textFileExtensions as readonly string[]).includes(extensionOf(path));

export const filePathProblem = (path: string): string | null => {
  if (path.trim() === "") {
    return "Enter a file path.";
  }
  if (path !== path.trim()) {
    return "Remove the spaces around the path.";
  }
  if (path.length > SKILL_FILE_PATH_MAX) {
    return `Use at most ${String(SKILL_FILE_PATH_MAX)} characters.`;
  }
  if (path.includes("\\") || path.startsWith("/")) {
    return "Use a relative path with forward slashes.";
  }
  const segments = path.split("/");
  if (segments.some((segment) => segment === "" || segment === "." || segment === "..")) {
    return "A path cannot contain empty, . or .. parts.";
  }
  if (segments.some((segment) => !filePathSegmentPattern.test(segment))) {
    return "Use only letters, digits, dots, hyphens and underscores.";
  }
  if (segments[0]?.toLowerCase() === SKILL_SCRIPTS_DIRECTORY) {
    return "A scripts/ folder is not allowed: Motionile never runs skill files.";
  }
  if (path.toLowerCase() === SKILL_MAIN_FILE.toLowerCase()) {
    return `${SKILL_MAIN_FILE} is the skill itself. Write it in the editor.`;
  }
  if (!isEditableTextPath(path)) {
    return `Use one of ${allowedFileTypesLabel}. Images arrive through import.`;
  }
  return null;
};

const foldedPath = (path: string): string => path.normalize("NFKC").toLowerCase();

export const skillFormSchema = z
  .object({
    name: z
      .string()
      .trim()
      .min(1, "Enter a name.")
      .max(SKILL_NAME_MAX, `Use at most ${String(SKILL_NAME_MAX)} characters.`)
      .regex(skillSlugPattern, "Use lowercase letters, digits and single hyphens."),
    description: z
      .string()
      .trim()
      .min(1, "Describe when this skill helps.")
      .max(SKILL_DESCRIPTION_MAX, `Use at most ${String(SKILL_DESCRIPTION_MAX)} characters.`)
      .refine((value) => !markupPattern.test(value), "Remove HTML or XML tags."),
    license: z
      .string()
      .trim()
      .max(SKILL_LICENSE_MAX, `Use at most ${String(SKILL_LICENSE_MAX)} characters.`),
    layer: zSkillLayer,
    tokens: z
      .string()
      .trim()
      .max(SKILL_TOKENS_MAX, `Use at most ${String(SKILL_TOKENS_MAX)} characters.`),
    body: z
      .string()
      .trim()
      .min(1, "Write the instructions.")
      .max(SKILL_BODY_MAX, `Use at most ${String(SKILL_BODY_MAX)} characters.`),
    files: z.array(z.object({ path: z.string(), content: z.string() })),
    keepFiles: z.array(z.string()),
  })
  .superRefine((value, context) => {
    if (!isEditableLayer(value.layer)) {
      context.addIssue({
        code: "custom",
        path: ["layer"],
        message: FORMAT_SKILL_IMPORT_MESSAGE,
      });
    }
    if (value.layer === "style" && value.tokens === "") {
      context.addIssue({
        code: "custom",
        path: ["tokens"],
        message: "A style skill needs its colour token declarations.",
      });
    }
    const seen = new Set<string>();
    let total = 0;
    value.files.forEach((file, index) => {
      const problem = filePathProblem(file.path);
      if (problem !== null) {
        context.addIssue({ code: "custom", path: ["files", index, "path"], message: problem });
      }
      const folded = foldedPath(file.path);
      if (seen.has(folded)) {
        context.addIssue({
          code: "custom",
          path: ["files", index, "path"],
          message: "Another file already uses this path.",
        });
      }
      seen.add(folded);
      const size = utf8Length(file.content);
      total += size;
      if (size > SKILL_MAX_FILE_BYTES) {
        context.addIssue({
          code: "custom",
          path: ["files", index, "content"],
          message: "This file is larger than 1 MB.",
        });
      }
    });
    const kept = value.keepFiles.filter((path) => !seen.has(foldedPath(path)));
    if (value.files.length + kept.length > SKILL_MAX_FILES) {
      context.addIssue({
        code: "custom",
        path: ["files"],
        message: `A skill has at most ${String(SKILL_MAX_FILES)} files.`,
      });
    }
    if (total > SKILL_MAX_TOTAL_BYTES) {
      context.addIssue({
        code: "custom",
        path: ["files"],
        message: "The new files are larger than 5 MB together.",
      });
    }
  });

export type SkillFormValues = z.infer<typeof skillFormSchema>;

export const emptySkillForm: SkillFormValues = {
  name: "",
  description: "",
  license: "",
  layer: "domain",
  tokens: "",
  body: "",
  files: [],
  keepFiles: [],
};

export const toSkillDraft = (values: SkillFormValues): SkillDraft => {
  const files: DraftFile[] = values.files.map((file) => ({
    path: file.path,
    content: file.content,
  }));
  const replaced = new Set(files.map((file) => foldedPath(file.path)));
  const keepFiles = values.keepFiles.filter((path) => !replaced.has(foldedPath(path)));
  return {
    name: values.name,
    description: values.description,
    layer: values.layer,
    body: values.body,
    ...(values.license === "" ? {} : { license: values.license }),
    ...(values.layer === "style" && values.tokens !== "" ? { tokens: values.tokens } : {}),
    ...(files.length === 0 ? {} : { files }),
    ...(keepFiles.length === 0 ? {} : { keepFiles }),
  };
};

export const bodyLengthLabel = (length: number): string =>
  `${String(length)} / ${String(SKILL_BODY_MAX)} characters`;

export const parseLayer = (value: string): SkillLayer | null => {
  const parsed = zSkillLayer.safeParse(value);
  return parsed.success ? parsed.data : null;
};

export const skillIdSchema = z.uuid();

export const reviewReasonSchema = z.object({
  reason: z
    .string()
    .trim()
    .min(1, "Explain why this version is safe to release.")
    .max(REVIEW_REASON_MAX, `Use at most ${String(REVIEW_REASON_MAX)} characters.`),
});

export type ReviewReasonValues = z.infer<typeof reviewReasonSchema>;

const KILOBYTE = 1024;

export const formatBytes = (bytes: number): string => {
  if (bytes < KILOBYTE) {
    return `${String(bytes)} B`;
  }
  if (bytes < KILOBYTE * KILOBYTE) {
    return `${(bytes / KILOBYTE).toFixed(1)} KB`;
  }
  return `${(bytes / (KILOBYTE * KILOBYTE)).toFixed(1)} MB`;
};

export const archiveProblem = (file: File): string | null => {
  if (!file.name.toLowerCase().endsWith(".zip")) {
    return "Choose a .zip archive.";
  }
  if (file.size === 0) {
    return "This archive is empty.";
  }
  if (file.size > SKILL_MAX_TOTAL_BYTES) {
    return "This archive is larger than 5 MB.";
  }
  return null;
};

export const TRY_QUERY_MIN_CHARS = 3;
export const TRY_QUERY_MAX_CHARS = 2000;
export const PREVIEW_SECONDS = 10;

export const tryFormSchema = z.object({
  query: z
    .string()
    .trim()
    .min(TRY_QUERY_MIN_CHARS, "Describe what the preview should explain.")
    .max(TRY_QUERY_MAX_CHARS, "Keep the question under 2,000 characters."),
});

export type TryFormValues = z.output<typeof tryFormSchema>;
