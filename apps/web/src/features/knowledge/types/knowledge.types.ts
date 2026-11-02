import type { zSourcePreview, zSourceStatus, zSourceView } from "@motionile/api-contract";
import type { z } from "zod";

export type KnowledgeSource = z.output<typeof zSourceView>;
export type SourceStatus = z.output<typeof zSourceStatus>;
export type SourcePreview = z.output<typeof zSourcePreview>;

export interface UploadInput {
  file: File;
  title?: string;
}

export type UploadProgressHandler = (percent: number) => void;
