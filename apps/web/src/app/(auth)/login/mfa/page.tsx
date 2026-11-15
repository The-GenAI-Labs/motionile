import { Suspense } from "react";

import { siteConfig } from "@/config/site";
import { MfaChallengeForm } from "@/features/mfa/components/mfa-challenge-form";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Two-step verification",
  description:
    "Finish signing in to Motionile with a code from your authenticator app or a recovery code.",
  path: "/login/mfa",
  noIndex: true,
});

export default function Page() {
  return (
    <Suspense fallback={<p role="status">Loading…</p>}>
      <MfaChallengeForm supportEmail={siteConfig.contact.supportEmail} />
    </Suspense>
  );
}
