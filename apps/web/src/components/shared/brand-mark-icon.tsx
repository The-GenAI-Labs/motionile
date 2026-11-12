import { brandMark } from "@/config/brand-mark";
import { cn } from "@/lib/utils/cn";

interface BrandMarkIconProps {
  className?: string;
}

export function BrandMarkIcon({ className }: BrandMarkIconProps) {
  const { play } = brandMark;
  return (
    <svg
      viewBox={brandMark.viewBox}
      aria-hidden="true"
      focusable="false"
      className={cn("size-6 shrink-0", className)}
    >
      <polygon
        points={play.points}
        strokeWidth={play.outlineWidth}
        strokeLinejoin="round"
        className="fill-ink stroke-primary"
      />
    </svg>
  );
}
