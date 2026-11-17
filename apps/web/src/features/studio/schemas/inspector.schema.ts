import { z } from "zod";

import {
  MAX_FADE_MS,
  MAX_SPEED,
  MAX_TEXT_CHARS,
  MAX_TIMELINE_MS,
  MAX_TRACK_NAME_CHARS,
  MAX_TRANSITION_MS,
  MAX_VOLUME,
  MIN_CLIP_MS,
  MIN_SPEED,
  MIN_TRANSITION_MS,
} from "@/features/studio/lib/document";

const MS_PER_SECOND = 1_000;

const seconds = (minimumMs: number, maximumMs: number, label: string) =>
  z
    .number({ error: `Enter ${label} in seconds.` })
    .min(
      minimumMs / MS_PER_SECOND,
      `${label} must be at least ${(minimumMs / MS_PER_SECOND).toString()} seconds.`,
    )
    .max(
      maximumMs / MS_PER_SECOND,
      `${label} must be at most ${(maximumMs / MS_PER_SECOND).toString()} seconds.`,
    );

const bounded = (minimum: number, maximum: number, label: string) =>
  z
    .number({ error: `Enter a number for ${label}.` })
    .min(minimum, `${label} must be at least ${minimum.toString()}.`)
    .max(maximum, `${label} must be at most ${maximum.toString()}.`);

export const clipFormSchema = z.object({
  startSeconds: seconds(0, MAX_TIMELINE_MS, "The start"),
  durationSeconds: seconds(MIN_CLIP_MS, MAX_TIMELINE_MS, "The length"),
  inSeconds: seconds(0, MAX_TIMELINE_MS * MAX_SPEED, "The source in point"),
  speed: bounded(MIN_SPEED, MAX_SPEED, "the speed"),
  volumePercent: bounded(0, MAX_VOLUME * 100, "the volume"),
  fadeInSeconds: seconds(0, MAX_FADE_MS, "The fade in"),
  fadeOutSeconds: seconds(0, MAX_FADE_MS, "The fade out"),
  xPercent: bounded(-100, 200, "the horizontal position"),
  yPercent: bounded(-100, 200, "the vertical position"),
  scalePercent: bounded(5, 400, "the scale"),
  rotation: bounded(-360, 360, "the rotation"),
  opacityPercent: bounded(0, 100, "the opacity"),
  brightness: bounded(-1, 1, "the brightness"),
  contrast: bounded(0, 2, "the contrast"),
  saturation: bounded(0, 3, "the saturation"),
  content: z.string().max(MAX_TEXT_CHARS, `Use at most ${MAX_TEXT_CHARS.toString()} characters.`),
  font: z.enum(["sans", "mono", "display"]),
  size: bounded(8, 400, "the text size").int("Use a whole number for the text size."),
  weight: z.enum(["100", "200", "300", "400", "500", "600", "700", "800", "900"]),
  color: z.enum([
    "text",
    "muted",
    "accent",
    "ink",
    "paper",
    "brand",
    "lime",
    "lilac",
    "sky",
    "peach",
    "sun",
  ]),
  align: z.enum(["left", "center", "right"]),
  background: z.enum(["none", "box", "outline"]),
  transitionKind: z.enum(["cut", "crossfade", "fade_black", "slide_left", "zoom"]),
  transitionSeconds: seconds(MIN_TRANSITION_MS, MAX_TRANSITION_MS, "The transition"),
});

export type ClipFormValues = z.output<typeof clipFormSchema>;

export const trackFormSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Give the track a name.")
    .max(MAX_TRACK_NAME_CHARS, `Use at most ${MAX_TRACK_NAME_CHARS.toString()} characters.`),
});

export type TrackFormValues = z.input<typeof trackFormSchema>;
