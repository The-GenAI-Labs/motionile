import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { brandMark } from "@/config/brand-mark";
import { brandPalette, siteConfig } from "@/config/site";

const GEIST_FONT_DIRECTORY = join(process.cwd(), "node_modules/geist/dist/fonts");

export const loadBrandFonts = async () => {
  const [regular, semiBold, mono] = await Promise.all([
    readFile(join(GEIST_FONT_DIRECTORY, "geist-sans/Geist-Regular.ttf")),
    readFile(join(GEIST_FONT_DIRECTORY, "geist-sans/Geist-SemiBold.ttf")),
    readFile(join(GEIST_FONT_DIRECTORY, "geist-mono/GeistMono-Regular.ttf")),
  ]);
  return [
    { name: "Geist", data: regular, weight: 400, style: "normal" },
    { name: "Geist", data: semiBold, weight: 600, style: "normal" },
    { name: "Geist Mono", data: mono, weight: 400, style: "normal" },
  ] as const;
};

interface BrandMarkProps {
  size: number;
}

export function BrandMark({ size }: BrandMarkProps) {
  const { tile, play } = brandMark;
  return (
    <svg
      width={size}
      height={size}
      viewBox={brandMark.viewBox}
      role="img"
      aria-label={`${siteConfig.name} logo`}
    >
      <rect
        x={tile.x}
        y={tile.y}
        width={tile.width}
        height={tile.height}
        rx={tile.rx}
        fill={brandPalette.background}
        stroke={brandPalette.border}
        strokeWidth={tile.strokeWidth}
      />
      <polygon
        points={play.points}
        fill={brandPalette.accent}
        stroke={brandPalette.accent}
        strokeWidth={play.strokeWidth}
        strokeLinejoin="round"
      />
    </svg>
  );
}
