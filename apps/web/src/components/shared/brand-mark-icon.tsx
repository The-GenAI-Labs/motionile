import { brandMark } from "@/config/brand-mark";
import { cn } from "@/lib/utils/cn";

interface BrandMarkIconProps {
  className?: string;
}

export function BrandMarkIcon({ className }: BrandMarkIconProps) {
  const { tile, play } = brandMark;
  return (
    <svg
      viewBox={brandMark.viewBox}
      aria-hidden="true"
      focusable="false"
      className={cn("size-6 shrink-0", className)}
    >
      <rect
        x={tile.x}
        y={tile.y}
        width={tile.width}
        height={tile.height}
        rx={tile.rx}
        strokeWidth={tile.strokeWidth}
        className="fill-background stroke-border"
      />
      <polygon
        points={play.points}
        strokeWidth={play.strokeWidth}
        strokeLinejoin="round"
        className="fill-primary stroke-primary"
      />
    </svg>
  );
}
