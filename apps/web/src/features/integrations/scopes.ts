import type { ScopeName } from "@motionile/api-contract";

export interface ScopeDescription {
  label: string;
  allows: string;
  spendsCredits: boolean;
  writes: boolean;
}

export const scopeDescriptions = {
  "catalog:read": {
    label: "Browse the catalog",
    allows: "Read categories and topics.",
    spendsCredits: false,
    writes: false,
  },
  "skills:read": {
    label: "Read skills and styles",
    allows: "Read your skills, the available styles and the authoring guide.",
    spendsCredits: false,
    writes: false,
  },
  "videos:read": {
    label: "See your videos",
    allows: "Read your videos, storyboards and voices.",
    spendsCredits: false,
    writes: false,
  },
  "videos:create": {
    label: "Create videos",
    allows: "Create, render and revise videos. This spends credits.",
    spendsCredits: true,
    writes: true,
  },
  "videos:manage": {
    label: "Manage videos",
    allows: "Edit and approve storyboards, cancel and delete videos, and manage share links.",
    spendsCredits: false,
    writes: true,
  },
  "credits:read": {
    label: "See your credits",
    allows: "Read your credit balance and estimates.",
    spendsCredits: false,
    writes: false,
  },
  "knowledge:read": {
    label: "See your knowledge sources",
    allows: "List your knowledge sources and their status.",
    spendsCredits: false,
    writes: false,
  },
  "knowledge:write": {
    label: "Add knowledge sources",
    allows: "Add web pages to your knowledge library.",
    spendsCredits: false,
    writes: true,
  },
  "memory:read": {
    label: "See your memories",
    allows: "List the memories Motionile keeps about you.",
    spendsCredits: false,
    writes: false,
  },
  "memory:write": {
    label: "Propose memories",
    allows: "Ask Motionile to remember something, after you confirm it.",
    spendsCredits: false,
    writes: true,
  },
  "publishing:read": {
    label: "See your publishing",
    allows: "Read your connected accounts and the status of publications.",
    spendsCredits: false,
    writes: false,
  },
  "publishing:write": {
    label: "Draft and publish posts",
    allows: "Draft posts and publish them after you confirm. Publishing spends credits.",
    spendsCredits: true,
    writes: true,
  },
  "studio:read": {
    label: "See your Studio projects",
    allows: "Read your Studio projects, their timelines, media and exports.",
    spendsCredits: false,
    writes: false,
  },
  "studio:write": {
    label: "Edit and export Studio projects",
    allows: "Edit Studio timelines and export them as videos. Exporting spends credits.",
    spendsCredits: true,
    writes: true,
  },
} as const satisfies Readonly<Record<ScopeName, ScopeDescription>>;

export const SCOPE_NAMES = Object.keys(scopeDescriptions) as ScopeName[];

export const isScopeName = (value: string): value is ScopeName =>
  (SCOPE_NAMES as readonly string[]).includes(value);

export const scopeLabel = (scope: string): string =>
  isScopeName(scope) ? scopeDescriptions[scope].label : scope;
