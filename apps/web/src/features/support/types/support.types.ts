import type { zContactCreateRequest } from "@motionile/api-contract";
import type { z } from "zod";

export type ContactInput = z.input<typeof zContactCreateRequest>;

export interface ContactSubmission {
  input: ContactInput;
  turnstileToken: string;
}
