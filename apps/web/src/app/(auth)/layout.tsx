import Link from "next/link";
import type { ReactNode } from "react";

import { Providers } from "@/app/providers";
import { SiteLogo } from "@/components/layouts/site-logo";
import { AuthShowcase } from "@/features/marketing/components/auth-showcase";
import { displaySerif } from "@/lib/fonts/display";

export const metadata = { robots: { index: false, follow: false } };

const legalLinkClassName =
  "rounded-sm transition-colors hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <Providers>
      <div className={`min-h-dvh bg-ink text-foreground ${displaySerif.variable}`}>
        <div className="mx-auto grid min-h-dvh w-full max-w-[120rem] gap-4 p-3 lg:grid-cols-2">
          <main className="relative flex flex-col px-4 py-8 sm:px-10 lg:px-16">
            <div
              aria-hidden="true"
              className="absolute -top-24 -left-24 size-80 rounded-full bg-brand/10 blur-[110px] lg:hidden"
            />
            <SiteLogo className="relative" />
            <div className="relative mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-12">
              {children}
            </div>
            <nav aria-label="Legal" className="relative flex gap-5 text-xs text-muted-foreground">
              <Link href="/legal/terms" className={legalLinkClassName}>
                Terms
              </Link>
              <Link href="/legal/privacy" className={legalLinkClassName}>
                Privacy
              </Link>
            </nav>
          </main>
          <aside className="hidden lg:sticky lg:top-3 lg:block lg:h-[calc(100dvh-1.5rem)]">
            <AuthShowcase />
          </aside>
        </div>
      </div>
    </Providers>
  );
}
