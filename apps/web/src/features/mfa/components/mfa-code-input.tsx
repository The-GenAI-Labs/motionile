"use client";

import type { Ref } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { digitsOnly, TOTP_CODE_LENGTH } from "@/features/mfa/schemas/mfa.schema";
import type { MfaMethod } from "@/features/mfa/types/mfa.types";

const RECOVERY_INPUT_MAX_LENGTH = 16;
const TOTP_HINT = "Open your authenticator app and enter the six-digit code shown for Motionile.";
const RECOVERY_HINT = "Each recovery code has ten characters and works once. Dashes are optional.";

interface MfaCodeInputProps {
  id: string;
  method: MfaMethod;
  name: string;
  value: string;
  onChange: (value: string) => void;
  onBlur: () => void;
  ref?: Ref<HTMLInputElement>;
  error?: string | undefined;
  disabled?: boolean;
  label?: string;
}

export function MfaCodeInput({
  id,
  method,
  name,
  value,
  onChange,
  onBlur,
  ref,
  error,
  disabled = false,
  label,
}: MfaCodeInputProps) {
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const totp = method === "totp";
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label ?? (totp ? "Authentication code" : "Recovery code")}</Label>
      <Input
        id={id}
        ref={ref}
        name={name}
        value={value}
        onBlur={onBlur}
        onChange={(event) => {
          onChange(totp ? digitsOnly(event.target.value) : event.target.value);
        }}
        inputMode={totp ? "numeric" : "text"}
        autoComplete={totp ? "one-time-code" : "off"}
        pattern={totp ? "[0-9]*" : undefined}
        maxLength={totp ? TOTP_CODE_LENGTH : RECOVERY_INPUT_MAX_LENGTH}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${hintId} ${errorId}` : hintId}
        className="h-11 font-mono text-lg tracking-widest"
      />
      <p id={hintId} className="text-sm text-muted-foreground">
        {totp ? TOTP_HINT : RECOVERY_HINT}
      </p>
      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
