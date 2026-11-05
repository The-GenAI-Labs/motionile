import { notFound } from "next/navigation";
import { z } from "zod";

export const uuidParam = (value: string): string => {
  const parsed = z.uuid().safeParse(value);
  if (!parsed.success) {
    notFound();
  }
  return parsed.data;
};

export const firstSearchParam = (value: string | string[] | undefined): string | null => {
  const single = Array.isArray(value) ? value[0] : value;
  return single === undefined || single.trim() === "" ? null : single.trim();
};
