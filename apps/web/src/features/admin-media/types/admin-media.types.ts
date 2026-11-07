import type { zMediaUsageKind, zMediaUsageRow, zMediaUsageView } from "@motionile/api-contract";
import type { z } from "zod";

export type MediaUsage = z.output<typeof zMediaUsageView>;
export type MediaUsageRow = z.output<typeof zMediaUsageRow>;
export type MediaUsageKind = z.output<typeof zMediaUsageKind>;
