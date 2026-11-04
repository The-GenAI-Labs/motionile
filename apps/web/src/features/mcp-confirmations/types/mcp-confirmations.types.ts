import type { zConfirmationResultView, zPendingConfirmationView } from "@motionile/api-contract";
import type { z } from "zod";

export type PendingConfirmation = z.output<typeof zPendingConfirmationView>;
export type ConfirmationResult = z.output<typeof zConfirmationResultView>;
