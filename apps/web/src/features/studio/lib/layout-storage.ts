import { z } from "zod";

const STORAGE_PREFIX = "mo-studio-layout:";

const layoutSchema = z.object({ chatPercent: z.number().min(0).max(100) });

export type StoredLayout = z.output<typeof layoutSchema>;

const keyFor = (userId: string): string => `${STORAGE_PREFIX}${userId}`;

export const readStoredLayout = (userId: string): StoredLayout | null => {
  try {
    const raw = window.localStorage.getItem(keyFor(userId));
    if (raw === null) {
      return null;
    }
    const parsed = layoutSchema.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
};

export const writeStoredLayout = (userId: string, layout: StoredLayout): void => {
  try {
    window.localStorage.setItem(keyFor(userId), JSON.stringify(layoutSchema.parse(layout)));
  } catch {
    return;
  }
};
