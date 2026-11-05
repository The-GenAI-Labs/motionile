import { zScopeName } from "@motionile/api-contract";
import { z } from "zod";

import type { ApiKeyCreateInput } from "@/features/integrations/types/integrations.types";

export const INTEGRATIONS_PAGE_SIZE = 20;

export const DEFAULT_MAX_DAILY_CREDIT_LIMIT = 5000;

export const DEFAULT_DAILY_CREDIT_LIMIT = 200;

export const API_KEY_NAME_MAX = 64;

export const API_KEY_MAX_EXPIRY_DAYS = 365;

const DAY_MS = 86_400_000;

const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

export const settingNumber = (value: unknown, fallback: number): number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : fallback;

export const creditLimitField = (maximum: number) =>
  z
    .string()
    .trim()
    .min(1, "Enter a daily credit limit.")
    .regex(/^\d+$/, "Enter a whole number of credits.")
    .refine(
      (value) => Number(value) <= maximum,
      `The daily limit can be at most ${String(maximum)} credits.`,
    );

export const grantLimitFormSchema = (maximum: number) =>
  z.object({ dailyCreditLimit: creditLimitField(maximum) });

export type GrantLimitFormValues = z.infer<ReturnType<typeof grantLimitFormSchema>>;

export const endOfLocalDay = (date: string): Date => new Date(`${date}T23:59:59`);

export const toDateInputValue = (date: Date): string => {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${String(date.getFullYear())}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
};

export const expiryBounds = (now: Date): { min: string; max: string } => ({
  min: toDateInputValue(new Date(now.getTime() + DAY_MS)),
  max: toDateInputValue(new Date(now.getTime() + (API_KEY_MAX_EXPIRY_DAYS - 1) * DAY_MS)),
});

export const apiKeyFormSchema = (maximum: number, now: () => Date = () => new Date()) =>
  z
    .object({
      name: z
        .string()
        .trim()
        .min(1, "Give the key a name.")
        .max(API_KEY_NAME_MAX, `Use at most ${String(API_KEY_NAME_MAX)} characters.`),
      scopes: z.array(zScopeName).min(1, "Choose at least one permission."),
      expiresOn: z.string(),
      dailyCreditLimit: z.string().trim(),
    })
    .superRefine((values, context) => {
      if (values.expiresOn !== "") {
        const current = now();
        const expiry = DATE_PATTERN.test(values.expiresOn) ? endOfLocalDay(values.expiresOn) : null;
        const latest = current.getTime() + API_KEY_MAX_EXPIRY_DAYS * DAY_MS;
        if (
          expiry === null ||
          Number.isNaN(expiry.getTime()) ||
          expiry.getTime() <= current.getTime() ||
          expiry.getTime() > latest
        ) {
          context.addIssue({
            code: "custom",
            path: ["expiresOn"],
            message: "Choose a date after today and within one year.",
          });
        }
      }
      if (values.dailyCreditLimit !== "") {
        const parsed = creditLimitField(maximum).safeParse(values.dailyCreditLimit);
        if (!parsed.success) {
          context.addIssue({
            code: "custom",
            path: ["dailyCreditLimit"],
            message: parsed.error.issues[0]?.message ?? "Enter a valid daily credit limit.",
          });
        }
      }
    });

export type ApiKeyFormValues = z.infer<ReturnType<typeof apiKeyFormSchema>>;

export const buildApiKeyRequest = (values: ApiKeyFormValues): ApiKeyCreateInput => ({
  name: values.name.trim(),
  scopes: [...new Set(values.scopes)],
  ...(values.expiresOn === "" ? {} : { expiresAt: endOfLocalDay(values.expiresOn).toISOString() }),
  ...(values.dailyCreditLimit.trim() === ""
    ? {}
    : { dailyCreditLimit: Number(values.dailyCreditLimit.trim()) }),
});

export const MCP_GUIDE_PATH = "/integrations/mcp";
