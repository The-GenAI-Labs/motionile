import { ApiError } from "@/lib/api/api-error";

export const authErrorMessages: Readonly<Record<string, string>> = {
  turnstile_required: "Complete the security check to continue.",
  turnstile_failed: "The security check failed. Please try again.",
  turnstile_unavailable: "The security check is unavailable. Try again shortly.",
  unauthenticated: "Please sign in to continue.",
  token_expired: "Your session expired. Please sign in again.",
  invalid_credentials: "The identifier or password is incorrect.",
  invalid_challenge: "The code is invalid or expired. Request a new code.",
  refresh_conflict: "Your session is updating. Please try again.",
  refresh_reused: "Please sign in again to secure your account.",
  session_expired: "Your session expired. Please sign in again.",
  origin_forbidden: "This request could not be verified. Reload the page and try again.",
  origin_not_allowed: "This request could not be verified. Reload the page and try again.",
  csrf_failed: "This request could not be verified. Reload the page and try again.",
  verification_required: "Verify your contact to finish signing in.",
  account_suspended: "Sign-in is unavailable. Please contact support.",
  not_found: "This item is no longer available.",
  verification_conflict: "Verification could not be completed. Start again.",
  password_already_set: "A password already exists. Use Change password.",
  verified_contact_required: "Verify a contact before continuing.",
  last_sign_in_method: "Add another sign-in method before removing this account.",
  validation_failed: "Check your details and try again.",
  invalid_identifier: "Enter a valid email address or phone number.",
  password_policy: "Use a password between 10 and 128 characters.",
  password_breached: "This password has appeared in a data breach. Choose another.",
  invalid_redirect: "The destination is invalid. Return to the dashboard.",
  service_unavailable: "The service is temporarily unavailable. Please try again.",
  oauth_failed: "We could not complete provider sign-in. Please try again.",
  consent_version_outdated:
    "The Terms or the Privacy Policy were just updated. Review them, tick the box again and retry.",
  mfa_required: "Enter a code from your authenticator app to finish signing in.",
  invalid_mfa_code: "That code did not work. Check it and try again.",
  mfa_already_enrolled: "Two-step verification is already on for your account.",
  mfa_setup_required: "This setup expired. Start the setup again to get a new key.",
  mfa_not_enrolled: "Two-step verification is not on for this account.",
  mfa_required_by_role: "Your role requires two-step verification, so it cannot be turned off.",
  mfa_enrollment_required:
    "Set up two-step verification on your account before using the admin console.",
  reauthentication_required: "Confirm it is you to make this change, then try again.",
  reauthentication_factor_required:
    "Two-step verification is on, so confirm with your authenticator app or a recovery code.",
};

export const authErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "rate_limited" || normalized.code === "otp_cooldown")
    return `Please wait ${String(normalized.retryAfterSeconds ?? 60)} seconds before trying again.`;
  return (
    authErrorMessages[normalized.code] ??
    `Something went wrong. Please try again.${normalized.requestId ? ` Request ID: ${normalized.requestId}` : ""}`
  );
};
