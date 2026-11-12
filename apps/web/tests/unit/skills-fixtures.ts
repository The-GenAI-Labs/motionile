import type {
  SkillVersion,
  SkillVersionDetail,
  SystemSkillSummary,
  UserSkill,
  UserSkillDetail,
} from "@/features/skills/types/skills.types";

export const SKILL_ID = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8091";
export const OTHER_SKILL_ID = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8092";
export const VERSION_ID = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8093";
export const OWNER_ID = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8094";
export const SYSTEM_SKILL_ID = "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8095";

export const userSkill = (overrides: Partial<UserSkill> = {}): UserSkill => ({
  id: SKILL_ID,
  slug: "kinetic-explainer",
  name: "kinetic-explainer",
  description: "Shows how to pace short kinetic text scenes.",
  layer: "visual",
  status: "active",
  enabled: true,
  currentVersion: 2,
  latestVersion: 2,
  latestScanStatus: "passed",
  createdAt: "2026-10-20T09:00:00.000Z",
  updatedAt: "2026-10-21T09:00:00.000Z",
  ...overrides,
});

export const systemSkill = (overrides: Partial<SystemSkillSummary> = {}): SystemSkillSummary => ({
  id: SYSTEM_SKILL_ID,
  slug: "flow-diagram",
  name: "Flow diagram",
  description: "Explains data flow with animated boxes and arrows.",
  layer: "visual",
  ...overrides,
});

export const skillVersion = (overrides: Partial<SkillVersion> = {}): SkillVersion => ({
  version: 1,
  checksum: "0123456789abcdef",
  createdAt: "2026-10-20T09:00:00.000Z",
  activatedAt: "2026-10-20T09:01:00.000Z",
  isCurrent: false,
  layer: "visual",
  overridden: false,
  reasons: [],
  scanStatus: "passed",
  scanWarnings: [],
  scannedAt: "2026-10-20T09:01:00.000Z",
  warnings: [],
  ...overrides,
});

export const skillDetail = (overrides: Partial<UserSkillDetail> = {}): UserSkillDetail => ({
  ...userSkill(),
  versions: [
    skillVersion({ version: 2, isCurrent: true }),
    skillVersion({ version: 1, isCurrent: false }),
  ],
  ...overrides,
});

export const versionDetail = (overrides: Partial<SkillVersionDetail> = {}): SkillVersionDetail => ({
  ...skillVersion(),
  name: "kinetic-explainer",
  description: "Shows how to pace short kinetic text scenes.",
  license: "MIT",
  tokens: null,
  formatBase: null,
  overrideReason: null,
  body: "# Kinetic explainer\n\nKeep each key term on screen for one beat.",
  files: [
    {
      path: "examples/pacing.md",
      contentType: "text/markdown",
      sha256: "ab".repeat(32),
      sizeBytes: 120,
    },
  ],
  ...overrides,
});

export const flaggedReasons = [
  { code: "override_system", source: "rules", path: null },
  { code: "exfiltration", source: "rules", path: "notes/links.md" },
];

export const validReport = {
  valid: true,
  errors: [],
  warnings: [{ code: "key_ignored", message: "The frontmatter key 'allowed-tools' is ignored." }],
  name: "kinetic-explainer",
  layer: "visual" as const,
  fileCount: 2,
};

export const invalidReport = {
  valid: false,
  errors: [
    {
      code: "scripts_not_allowed",
      message: "A scripts/ directory is not allowed: Motionile never runs skill files.",
      path: "scripts/run.js",
    },
  ],
  warnings: [],
  name: "kinetic-explainer",
  layer: "visual" as const,
  fileCount: 3,
};
