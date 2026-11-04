"use client";

import { CircleCheckIcon, InfoIcon, TriangleAlertIcon, XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { callbackFailureMessage } from "@/features/publishing/errors";
import { platformName } from "@/features/publishing/platforms";
import type { ConnectionCallback } from "@/features/publishing/types/publishing.types";

interface ConnectionResultProps {
  callback: ConnectionCallback;
  onDismiss: () => void;
}

const subject = (callback: ConnectionCallback): string =>
  callback.platform === null ? "The platform" : platformName(callback.platform);

const messageFor = (callback: ConnectionCallback): string => {
  if (callback.result === "connected") {
    return `${subject(callback)} is connected. You can now choose it when you publish.`;
  }
  if (callback.result === "denied") {
    return `You chose not to give Motionile access to ${subject(callback)}, so nothing was connected.`;
  }
  return `${subject(callback)} was not connected. ${callbackFailureMessage(callback.code)}`;
};

function ResultIcon({ result }: { result: ConnectionCallback["result"] }) {
  if (result === "failed") {
    return (
      <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />
    );
  }
  if (result === "connected") {
    return <CircleCheckIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />;
  }
  return <InfoIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />;
}

export function ConnectionResult({ callback, onDismiss }: ConnectionResultProps) {
  const failed = callback.result === "failed";
  return (
    <div
      role={failed ? "alert" : "status"}
      className="flex items-start gap-3 rounded-lg border bg-surface p-4 text-sm"
    >
      <ResultIcon result={callback.result} />
      <p className="flex-1">{messageFor(callback)}</p>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        aria-label="Dismiss message"
        onClick={onDismiss}
      >
        <XIcon aria-hidden="true" />
      </Button>
    </div>
  );
}
