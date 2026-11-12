import Link from "next/link";

import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { siteConfig } from "@/config/site";
import { wordmarkSans } from "@/lib/fonts/wordmark";
import { cn } from "@/lib/utils/cn";

interface SiteLogoProps {
  className?: string;
}

export function SiteLogo({ className }: SiteLogoProps) {
  return (
    <Link
      href="/"
      className={cn(
        "inline-flex items-center gap-2.5 rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
        className,
      )}
    >
      <BrandMarkIcon className="size-7" />
      <span
        className={cn(wordmarkSans.className, "text-[1.1875rem] leading-none tracking-[-0.045em]")}
      >
        {siteConfig.name}
      </span>
    </Link>
  );
}
