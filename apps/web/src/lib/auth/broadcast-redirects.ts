import { subscribeAuth } from "@/lib/auth/broadcast";
import { AUTH_ROUTES, isAuthPath, safeNextPath } from "@/lib/auth/routes";

export const followAuthBroadcasts = (beforeSignedOutRedirect?: () => void): (() => void) => {
  let redirected = false;
  return subscribeAuth((message) => {
    if (redirected) return;
    if (message === "signed-out" || message === "expired") {
      beforeSignedOutRedirect?.();
      redirected = true;
      const next = safeNextPath(`${window.location.pathname}${window.location.search}`);
      window.location.replace(
        message === "expired"
          ? `${AUTH_ROUTES.login}?next=${encodeURIComponent(next)}&reason=expired`
          : AUTH_ROUTES.login,
      );
    } else if (message === "signed-in" && isAuthPath(window.location.pathname)) {
      redirected = true;
      window.location.replace(AUTH_ROUTES.dashboard);
    }
  });
};
