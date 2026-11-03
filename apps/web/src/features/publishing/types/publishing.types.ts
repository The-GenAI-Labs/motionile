import type {
  zAccountLimitsView,
  zAccountStatus,
  zAccountView,
  zPlatform,
  zSelectionCandidateView,
  zSelectionResultView,
  zSelectionView,
} from "@motionile/api-contract";
import type { LucideIcon } from "lucide-react";
import type { z } from "zod";

export type Platform = z.output<typeof zPlatform>;
export type AccountStatus = z.output<typeof zAccountStatus>;
export type PublishingAccount = z.output<typeof zAccountView>;
export type AccountLimits = z.output<typeof zAccountLimitsView>;
export type SelectionView = z.output<typeof zSelectionView>;
export type SelectionCandidate = z.output<typeof zSelectionCandidateView>;
export type SelectionResult = z.output<typeof zSelectionResultView>;

export type PlatformKind = "video" | "social" | "blog";
export type ConnectionMethod = "oauth" | "key";
export type CallbackResult = "connected" | "selection" | "denied" | "failed";

export interface ConnectionCallback {
  result: CallbackResult;
  platform: Platform | null;
  selection: string | null;
  code: string | null;
}

export interface PlatformVariant {
  id: string;
  label: string;
}

export interface KeyField {
  name: string;
  label: string;
  kind: "text" | "url" | "secret";
  placeholder: string;
  hint: string;
  autoComplete: "off" | "username";
  maxLength: number;
  required: boolean;
  format?: { pattern: RegExp; message: string };
}

export interface KeyForm {
  steps: readonly string[];
  helpUrl: string;
  helpLabel: string;
  fields: readonly KeyField[];
}

export interface PlatformInfo {
  id: Platform;
  name: string;
  kind: PlatformKind;
  method: ConnectionMethod;
  icon: LucideIcon;
  summary: string;
  access: string;
  note: string | null;
  variants: readonly PlatformVariant[];
  keyForm: KeyForm | null;
}

export interface AccountListFilters {
  includeDisconnected: boolean;
}

export interface OAuthStartInput {
  platform: Platform;
  variant: string;
}

export interface KeyConnectInput {
  platform: Platform;
  credentials: Readonly<Record<string, string>>;
}

export interface SelectionChoiceInput {
  selectionId: string;
  externalAccountIds: readonly string[];
}
