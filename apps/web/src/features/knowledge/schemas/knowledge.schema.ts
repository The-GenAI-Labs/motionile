import { zAddUrlRequest, zBodyKnowledgeUploadDocument } from "@motionile/api-contract";
import { z } from "zod";

import type { KnowledgeSource, SourceStatus } from "@/features/knowledge/types/knowledge.types";

export const MAX_URL_LENGTH = 2048;
export const MAX_TITLE_LENGTH = 200;
export const SOURCES_PAGE_SIZE = 50;
export const PREVIEW_PAGE_SIZE = 5;
export const DOCUMENT_EXTENSIONS = [".pdf", ".docx", ".md", ".markdown", ".txt"] as const;
export const DOCUMENT_ACCEPT = DOCUMENT_EXTENSIONS.join(",");
export const DOCUMENT_FORMAT_LABEL = "PDF, DOCX, Markdown or plain text";

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const BYTES_PER_KIB = 1024;
const BYTES_PER_MIB = BYTES_PER_KIB * BYTES_PER_KIB;

export const addUrlRequestSchema = zAddUrlRequest;
export const uploadMetadataSchema = zBodyKnowledgeUploadDocument.omit({ file: true });

export const sourceStatusLabels = {
  pending: "Queued",
  ingesting: "Reading",
  ready: "Ready",
  failed: "Failed",
} as const satisfies Record<SourceStatus, string>;

export const isSourceActive = (source: KnowledgeSource): boolean =>
  source.status === "pending" || source.status === "ingesting";

export const sourceDisplayName = (source: KnowledgeSource): string =>
  source.title ?? source.uri ?? "Untitled document";

export const formatByteSize = (bytes: number): string => {
  if (bytes >= BYTES_PER_MIB) {
    return `${(bytes / BYTES_PER_MIB).toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / BYTES_PER_KIB)).toString()} KB`;
};

export const urlProblem = (value: string, allowLocalHttp: boolean): string | null => {
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return "Enter a full web address, for example https://example.com/article.";
  }
  if (parsed.username !== "" || parsed.password !== "") {
    return "Remove the username and password from the address.";
  }
  if (parsed.protocol === "https:") {
    return null;
  }
  if (parsed.protocol === "http:") {
    return allowLocalHttp && LOOPBACK_HOSTS.has(parsed.hostname)
      ? null
      : "Only https addresses can be added. Use the secure version of the page.";
  }
  return "The address must start with https://.";
};

export const urlFormSchema = (allowLocalHttp: boolean) =>
  z.object({
    url: z
      .string()
      .trim()
      .min(1, "Enter the address of a web page.")
      .max(MAX_URL_LENGTH, `The address must be ${String(MAX_URL_LENGTH)} characters or fewer.`)
      .superRefine((value, context) => {
        const problem = urlProblem(value, allowLocalHttp);
        if (problem !== null) {
          context.addIssue({ code: "custom", message: problem });
        }
      }),
  });

export type UrlFormValues = z.input<ReturnType<typeof urlFormSchema>>;

const hasAcceptedExtension = (name: string): boolean =>
  DOCUMENT_EXTENSIONS.some((extension) => name.toLowerCase().endsWith(extension));

export const fileProblem = (file: File, maxBytes: number | null): string | null => {
  if (!hasAcceptedExtension(file.name)) {
    return `This file type is not supported. Choose ${DOCUMENT_FORMAT_LABEL}.`;
  }
  if (file.size === 0) {
    return "This file is empty.";
  }
  if (maxBytes !== null && file.size > maxBytes) {
    return `This file is ${formatByteSize(file.size)}. The limit is ${formatByteSize(maxBytes)}.`;
  }
  return null;
};

export const uploadFormSchema = (maxBytes: number | null) =>
  z.object({
    file: z
      .custom<File>((value) => value instanceof File, "Choose a document to upload.")
      .superRefine((file, context) => {
        if (!(file instanceof File)) {
          return;
        }
        const problem = fileProblem(file, maxBytes);
        if (problem !== null) {
          context.addIssue({ code: "custom", message: problem });
        }
      }),
    title: z
      .string()
      .trim()
      .max(MAX_TITLE_LENGTH, `The title must be ${String(MAX_TITLE_LENGTH)} characters or fewer.`),
  });

export type UploadFormValues = z.input<ReturnType<typeof uploadFormSchema>>;
