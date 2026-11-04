import type {
  zAdminClientView,
  zAuthMethodName,
  zManualClientCreatedView,
  zManualClientCreateRequest,
  zRegistrationTypeName,
} from "@motionile/api-contract";
import type { z } from "zod";

export type McpClient = z.output<typeof zAdminClientView>;
export type CreatedClient = z.output<typeof zManualClientCreatedView>;
export type ClientCreateInput = z.input<typeof zManualClientCreateRequest>;
export type RegistrationType = z.output<typeof zRegistrationTypeName>;
export type AuthMethod = z.output<typeof zAuthMethodName>;

export interface ClientFilters {
  query?: string;
  registrationType?: RegistrationType;
  verified?: boolean;
  blocked?: boolean;
}

export type ClientStateAction = "unblock" | "verify" | "unverify";

export interface ClientStateInput {
  clientPk: string;
  action: ClientStateAction;
}

export interface BlockClientInput {
  clientPk: string;
  reason: string;
}
