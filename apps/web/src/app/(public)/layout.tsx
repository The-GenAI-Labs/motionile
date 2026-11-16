import type { ReactNode } from "react";

import { Analytics } from "@/components/layouts/analytics";
import { PublicFooter } from "@/components/layouts/public-footer";
import { PublicHeader } from "@/components/layouts/public-header";
import { MAIN_CONTENT_ID, SkipLink } from "@/components/layouts/skip-link";
import { PublicSessionRuntime } from "@/features/auth/components/public-session-runtime";

export default function PublicLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <div className="theme-paper flex min-h-dvh flex-col bg-ink text-foreground">
      <SkipLink />
      <PublicHeader />
      <main id={MAIN_CONTENT_ID} tabIndex={-1} className="flex-1 pt-16 outline-none">
        {children}
      </main>
      <PublicFooter />
      <Analytics />
      <PublicSessionRuntime />
    </div>
  );
}
