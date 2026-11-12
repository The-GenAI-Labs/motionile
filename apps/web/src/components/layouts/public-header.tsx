import Link from "next/link";

import { PublicHeaderShell } from "@/components/layouts/public-header-shell";
import { PublicMobileNav } from "@/components/layouts/public-mobile-nav";
import { SiteLogo } from "@/components/layouts/site-logo";
import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks, publicNavigation } from "@/config/navigation";

const navLinkClassName =
  "rounded-full px-3.5 py-2 text-sm text-subtle-foreground transition-colors hover:bg-foreground/5 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

export function PublicHeader() {
  return (
    <PublicHeaderShell>
      <SiteLogo />
      <nav aria-label="Primary" className="hidden md:block">
        <ul className="flex items-center gap-1 rounded-full border border-foreground/10 bg-foreground/[0.03] p-1">
          {publicNavigation.map((item) => (
            <li key={item.href}>
              <Link href={item.href} className={navLinkClassName}>
                {item.title}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="hidden items-center gap-2 md:flex">
        <Link href={publicAuthLinks.signIn.href} prefetch={false} className={navLinkClassName}>
          {publicAuthLinks.signIn.title}
        </Link>
        <Link
          href={publicAuthLinks.getStarted.href}
          prefetch={false}
          className={buttonVariants({
            variant: "brand",
            size: "sm",
            className: "rounded-full px-4",
          })}
        >
          {publicAuthLinks.getStarted.title}
        </Link>
      </div>
      <PublicMobileNav />
    </PublicHeaderShell>
  );
}
