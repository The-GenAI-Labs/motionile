import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const isConsentOutdated = (error: unknown): boolean =>
  ApiError.from(error).code === "consent_version_outdated";

export const consentErrorMessage = (error: unknown): string =>
  isConsentOutdated(error)
    ? "The Terms or the Privacy Policy changed again while you were reading. Review them and accept the latest versions."
    : authErrorMessage(error);
