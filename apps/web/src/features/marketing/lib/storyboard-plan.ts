export type PlanAspect = "16:9" | "9:16" | "1:1";

export interface PlannedScene {
  name: string;
  purpose: string;
  start: number;
  seconds: number;
}

export interface StoryboardPlan {
  topic: string;
  aspect: PlanAspect;
  seconds: number;
  scenes: PlannedScene[];
}

export const MIN_VIDEO_SECONDS = 10;
export const MAX_VIDEO_SECONDS = 120;
const DEFAULT_VIDEO_SECONDS = 45;
const MAX_TOPIC_LENGTH = 80;

const sceneShape = [
  { name: "Hook", purpose: "A question that makes the viewer stay", share: 0.15 },
  { name: "The idea", purpose: "The one picture that explains it", share: 0.35 },
  { name: "Worked example", purpose: "The idea applied, step by step", share: 0.35 },
  { name: "Recap", purpose: "One line to remember", share: 0.15 },
] as const;

const boundSeconds = (value: number): number =>
  Math.min(MAX_VIDEO_SECONDS, Math.max(MIN_VIDEO_SECONDS, Math.round(value)));

export function readSeconds(request: string): number {
  const minutes = /(\d+(?:\.\d+)?)\s*-?\s*(?:minutes?|mins?)\b/i.exec(request);
  if (minutes?.[1] !== undefined) {
    return boundSeconds(Number(minutes[1]) * 60);
  }
  const seconds = /(\d+)\s*-?\s*(?:seconds?|secs?|s)\b/i.exec(request);
  if (seconds?.[1] !== undefined) {
    return boundSeconds(Number(seconds[1]));
  }
  return DEFAULT_VIDEO_SECONDS;
}

export function readAspect(request: string): PlanAspect {
  if (/\b(vertical|shorts?|reels?|tiktok|stories|story)\b|9:16/i.test(request)) {
    return "9:16";
  }
  if (/\b(square|feed|linkedin)\b|1:1/i.test(request)) {
    return "1:1";
  }
  return "16:9";
}

export function readTopic(request: string): string {
  const [first = ""] = request.split(
    /,\s*(?=as\b|in\b|for\b|square\b|vertical\b|make\b|under\b|\d)|\s+(?:as a|in a|for a)\s+\d/i,
  );
  const topic = first
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[.?!]+$/, "");
  return topic.length > MAX_TOPIC_LENGTH ? `${topic.slice(0, MAX_TOPIC_LENGTH - 1)}…` : topic;
}

export function planStoryboard(request: string): StoryboardPlan {
  const seconds = readSeconds(request);
  let start = 0;
  const scenes = sceneShape.map((shape, index) => {
    const length =
      index === sceneShape.length - 1 ? seconds - start : Math.round(seconds * shape.share);
    const scene = { name: shape.name, purpose: shape.purpose, start, seconds: length };
    start += length;
    return scene;
  });
  return { topic: readTopic(request), aspect: readAspect(request), seconds, scenes };
}

export const formatClock = (totalSeconds: number): string =>
  `${Math.floor(totalSeconds / 60)}:${String(totalSeconds % 60).padStart(2, "0")}`;
