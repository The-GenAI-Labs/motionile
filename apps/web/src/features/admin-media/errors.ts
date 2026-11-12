import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminMediaGuidance: Readonly<Record<string, string>> = {
  forbidden: "Your account is not allowed to see media usage.",
};

export const adminMediaErrorMessage = (error: unknown): string =>
  adminMediaGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
