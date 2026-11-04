import type {
  zConsentApproveRequest,
  zConsentClientView,
  zConsentRequestView,
  zScopeView,
} from "@motionile/api-contract";
import type { z } from "zod";

export type ConsentRequest = z.output<typeof zConsentRequestView>;
export type ConsentClient = z.output<typeof zConsentClientView>;
export type ConsentScope = z.output<typeof zScopeView>;
export type ConsentApproval = z.input<typeof zConsentApproveRequest>;
