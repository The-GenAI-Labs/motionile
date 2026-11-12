import Link from "next/link";

import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { siteConfig } from "@/config/site";
import { cn } from "@/lib/utils/cn";

interface SiteLogoProps {
  className?: string;
}

export function SiteLogo({ className }: SiteLogoProps) {
  return (
    <Link
      href="/"
      className={cn(
        "inline-flex items-center gap-2 rounded-sm font-semibold tracking-tight focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
        className,
      )}
    >
      <BrandMarkIcon className="size-7" />
      <span>{siteConfig.name}</span>
    </Link>
  );
}
