import { z } from "zod";

import type { ContactInput } from "@/features/support/types/support.types";

export const CONTACT_NAME_MAX = 120;
export const CONTACT_SUBJECT_MAX = 200;
export const CONTACT_BODY_MAX = 5000;

export const contactFormSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter your name.")
    .max(CONTACT_NAME_MAX, `Use at most ${String(CONTACT_NAME_MAX)} characters.`),
  email: z.string().trim().pipe(z.email("Enter a valid email address.").max(254)),
  subject: z
    .string()
    .trim()
    .min(1, "Enter a subject.")
    .max(CONTACT_SUBJECT_MAX, `Use at most ${String(CONTACT_SUBJECT_MAX)} characters.`),
  body: z
    .string()
    .trim()
    .min(1, "Write your message.")
    .max(CONTACT_BODY_MAX, `Use at most ${String(CONTACT_BODY_MAX)} characters.`),
});

export type ContactFormValues = z.infer<typeof contactFormSchema>;

export const buildContactInput = (values: ContactFormValues): ContactInput => ({
  name: values.name.trim(),
  email: values.email.trim(),
  subject: values.subject.trim(),
  body: values.body.trim(),
});
