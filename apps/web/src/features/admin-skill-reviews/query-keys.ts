export const adminSkillReviewKeys = {
  all: ["admin-skill-reviews"] as const,
  flagged: () => [...adminSkillReviewKeys.all, "flagged"] as const,
};
