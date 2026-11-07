"use client";

import { PlayIcon } from "lucide-react";
import Image from "next/image";
import { type CSSProperties, useState } from "react";

import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { parseHex } from "@/features/brand/contrast";
import { brandFontFamily } from "@/features/brand/fonts";
import type { BrandFormValues } from "@/features/brand/schemas/brand.schema";
import type { WatermarkPosition } from "@/features/brand/types/brand.types";
import { cn } from "@/lib/utils/cn";

const aspects = [
  { value: "16:9", label: "16:9 landscape", frame: "aspect-video w-full" },
  { value: "9:16", label: "9:16 portrait", frame: "aspect-[9/16] w-1/2" },
  { value: "1:1", label: "1:1 square", frame: "aspect-square w-2/3" },
] as const;

const introAnimation = {
  fade: "animate-in fade-in",
  scale: "animate-in fade-in zoom-in-50",
  slide: "animate-in fade-in slide-in-from-bottom-8",
} as const satisfies Record<BrandFormValues["intro"]["motion"], string>;

const watermarkPlacement = {
  "top-left": "left-[4%] top-[4%]",
  "top-right": "right-[4%] top-[4%]",
  "bottom-left": "bottom-[4%] left-[4%]",
  "bottom-right": "bottom-[4%] right-[4%]",
} as const satisfies Record<WatermarkPosition, string>;

const captionPlacement = {
  bottom: "bottom-[8%]",
  middle: "top-1/2 -translate-y-1/2",
  top: "top-[8%]",
} as const satisfies Record<BrandFormValues["captionStyle"]["position"], string>;

export type PreviewValues = Pick<
  BrandFormValues,
  "palette" | "headingFont" | "bodyFont" | "captionStyle" | "watermark" | "intro" | "endCard"
>;

const color = (value: string): string | undefined => (parseHex(value) === null ? undefined : value);

export const translucent = (value: string, opacityPercent: number): string | undefined => {
  const rgb = parseHex(value);
  if (rgb === null) {
    return undefined;
  }
  const alpha = Math.min(Math.max(opacityPercent, 0), 100) / 100;
  return `rgb(${String(rgb[0])} ${String(rgb[1])} ${String(rgb[2])} / ${alpha.toFixed(2)})`;
};

const captionStyleOf = (style: BrandFormValues["captionStyle"]): CSSProperties => {
  const base: CSSProperties = {
    fontFamily: brandFontFamily(style.font),
    fontSize: `${String((style.sizePercent / 100) * 0.8)}em`,
    color: color(style.textColor),
  };
  if (style.background === "box") {
    return {
      ...base,
      backgroundColor: translucent(style.backgroundColor, style.backgroundOpacityPercent),
    };
  }
  if (style.background === "outline") {
    const outline = translucent(style.backgroundColor, style.backgroundOpacityPercent) ?? "";
    return {
      ...base,
      textShadow: `0 0 2px ${outline}, 0 0 2px ${outline}, 0 0 3px ${outline}`,
    };
  }
  return base;
};

interface FrameProps {
  values: PreviewValues;
  logoUrl: string | null;
  frame: string;
}

function Logo({
  url,
  className,
  style,
}: {
  url: string;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <span className={cn("relative block", className)} style={style}>
      <Image src={url} alt="" fill unoptimized sizes="8rem" className="object-contain" />
    </span>
  );
}

function Watermark({ values, logoUrl }: Omit<FrameProps, "frame">) {
  if (!values.watermark.enabled || logoUrl === null) {
    return null;
  }
  return (
    <Logo
      url={logoUrl}
      className={cn("absolute aspect-square", watermarkPlacement[values.watermark.position])}
      style={{
        width: `${String(values.watermark.scalePercent)}%`,
        opacity: values.watermark.opacityPercent / 100,
      }}
    />
  );
}

function SceneFrame({ values, logoUrl, frame }: FrameProps) {
  const { palette } = values;
  return (
    <div
      className={cn("relative overflow-hidden rounded-md border text-[0.625rem]", frame)}
      style={{ backgroundColor: color(palette.background) }}
    >
      <div className="absolute inset-[8%] flex flex-col justify-center gap-[6%]">
        <span
          className="block font-bold leading-tight"
          style={{
            fontFamily: brandFontFamily(values.headingFont),
            color: color(palette.text),
            fontSize: "1.6em",
          }}
        >
          How light becomes energy
        </span>
        <span
          className="block"
          style={{ fontFamily: brandFontFamily(values.bodyFont), color: color(palette.mutedText) }}
        >
          Plants turn sunlight into sugar in two steps.
        </span>
        <span className="flex gap-[4%]">
          <span
            className="block h-[0.5em] w-1/3 rounded-full"
            style={{ backgroundColor: color(palette.accent) }}
          />
          <span
            className="block h-[0.5em] w-1/5 rounded-full"
            style={{ backgroundColor: color(palette.secondary) }}
          />
        </span>
        <span
          className="block h-[18%] w-2/3 rounded-md"
          style={{ backgroundColor: color(palette.surface) }}
        />
      </div>
      <span
        className={cn(
          "absolute left-1/2 max-w-[84%] -translate-x-1/2 rounded px-[0.6em] py-[0.2em] text-center",
          captionPlacement[values.captionStyle.position],
        )}
        style={captionStyleOf(values.captionStyle)}
      >
        Sunlight splits water molecules
      </span>
      <Watermark values={values} logoUrl={logoUrl} />
    </div>
  );
}

function IntroFrame({ values, logoUrl, frame, run }: FrameProps & { run: number }) {
  const { palette, intro } = values;
  return (
    <div
      className={cn("relative grid place-items-center overflow-hidden rounded-md border", frame)}
      style={{ backgroundColor: color(palette.background) }}
    >
      {intro.enabled && logoUrl !== null ? (
        <span
          key={run}
          className={cn(
            "block w-1/3 motion-reduce:animate-none",
            run > 0 ? introAnimation[intro.motion] : "",
          )}
          style={{ animationDuration: `${String(intro.durationMs)}ms` }}
        >
          <Logo url={logoUrl} className="aspect-square w-full" />
        </span>
      ) : (
        <span className="px-[8%] text-center text-xs" style={{ color: color(palette.mutedText) }}>
          {logoUrl === null ? "Add a logo to use the intro." : "The logo intro is off."}
        </span>
      )}
    </div>
  );
}

function EndCardFrame({ values, frame }: Omit<FrameProps, "logoUrl">) {
  const { palette, endCard } = values;
  return (
    <div
      className={cn(
        "relative flex flex-col items-center justify-center gap-[6%] overflow-hidden rounded-md border p-[8%] text-center text-[0.625rem]",
        frame,
      )}
      style={{ backgroundColor: color(palette.background) }}
    >
      {endCard.enabled ? (
        <>
          <span
            className="block rounded-md px-[1em] py-[0.4em] font-bold"
            style={{
              fontFamily: brandFontFamily(values.headingFont),
              backgroundColor: color(palette.accent),
              color: color(palette.background),
              fontSize: "1.3em",
            }}
          >
            {endCard.ctaText.trim() || "Your call to action"}
          </span>
          {endCard.handle.trim() === "" ? null : (
            <span
              style={{ fontFamily: brandFontFamily(values.bodyFont), color: color(palette.text) }}
            >
              {endCard.handle}
            </span>
          )}
          {endCard.url.trim() === "" ? null : (
            <span
              className="break-all"
              style={{
                fontFamily: brandFontFamily(values.bodyFont),
                color: color(palette.mutedText),
              }}
            >
              {endCard.url}
            </span>
          )}
          {endCard.showCredits ? (
            <span className="text-[0.7em]" style={{ color: color(palette.mutedText) }}>
              Stock media credits appear here
            </span>
          ) : null}
        </>
      ) : (
        <span className="text-xs" style={{ color: color(palette.mutedText) }}>
          The end card is off.
        </span>
      )}
    </div>
  );
}

interface BrandPreviewProps {
  values: PreviewValues;
  logoUrl: string | null;
}

export function BrandPreview({ values, logoUrl }: BrandPreviewProps) {
  const [run, setRun] = useState(0);
  return (
    <section
      aria-labelledby="brand-preview-heading"
      className="space-y-3 rounded-xl border bg-surface p-4"
    >
      <div className="space-y-1">
        <h2 id="brand-preview-heading" className="text-lg font-semibold">
          Preview
        </h2>
        <p className="text-xs text-muted-foreground">
          A sketch of how videos look with this profile in each aspect ratio. Rendered videos follow
          the same colours, fonts and placements.
        </p>
      </div>
      <Tabs defaultValue="scene">
        <TabsList>
          <TabsTrigger value="intro">Intro</TabsTrigger>
          <TabsTrigger value="scene">Scene</TabsTrigger>
          <TabsTrigger value="end">End card</TabsTrigger>
        </TabsList>
        {(["intro", "scene", "end"] as const).map((tab) => (
          <TabsContent key={tab} value={tab} className="space-y-3">
            {tab === "intro" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!values.intro.enabled || logoUrl === null}
                onClick={() => {
                  setRun((current) => current + 1);
                }}
              >
                <PlayIcon aria-hidden="true" /> Play intro
              </Button>
            ) : null}
            <div className="grid gap-3">
              {aspects.map((aspect) => (
                <figure key={aspect.value} className="space-y-1">
                  {tab === "scene" ? (
                    <SceneFrame values={values} logoUrl={logoUrl} frame={aspect.frame} />
                  ) : null}
                  {tab === "intro" ? (
                    <IntroFrame values={values} logoUrl={logoUrl} frame={aspect.frame} run={run} />
                  ) : null}
                  {tab === "end" ? <EndCardFrame values={values} frame={aspect.frame} /> : null}
                  <figcaption className="font-mono text-xs text-muted-foreground">
                    {aspect.label}
                  </figcaption>
                </figure>
              ))}
            </div>
          </TabsContent>
        ))}
      </Tabs>
    </section>
  );
}
