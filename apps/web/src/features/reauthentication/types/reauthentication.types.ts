import type {
  zReauthenticateRequest,
  zReauthenticationResponse,
  zReauthenticationStatusResponse,
} from "@motionile/api-contract";
import type { z } from "zod";

export type ReauthenticationMethod = z.output<typeof zReauthenticateRequest>["method"];
export type ReauthenticationStatus = z.infer<typeof zReauthenticationStatusResponse>;
export type Reauthentication = z.infer<typeof zReauthenticationResponse>;
