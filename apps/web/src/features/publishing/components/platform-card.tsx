"use client";

import { Loader2Icon, PlugZapIcon } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { KeyConnectDialog } from "@/features/publishing/components/key-connect-dialog";
import { publishingErrorMessage } from "@/features/publishing/errors";
import { useStartOAuth } from "@/features/publishing/hooks/use-oauth-connect";
import type { PlatformInfo } from "@/features/publishing/types/publishing.types";

interface PlatformCardProps {
  platform: PlatformInfo;
  available: boolean;
  connectedCount: number;
}

const connectedText = (count: number): string =>
  count === 1 ? "1 account connected" : `${String(count)} accounts connected`;

function OAuthButtons({ platform }: { platform: PlatformInfo }) {
  const start = useStartOAuth();
  const [variant, setVariant] = useState<string | null>(null);
  const busy = start.isPending || start.isSuccess;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {platform.variants.map((item) => {
          const single = platform.variants.length === 1;
          const label = single
            ? `Connect ${platform.name}`
            : `Connect ${platform.name} ${item.label}`;
          return (
            <Button
              key={item.id}
              type="button"
              size="sm"
              disabled={busy}
              aria-busy={busy && variant === item.id}
              onClick={() => {
                setVariant(item.id);
                start.mutate({ platform: platform.id, variant: item.id });
              }}
            >
              {busy && variant === item.id ? (
                <Loader2Icon
                  aria-hidden="true"
                  className="animate-spin motion-reduce:animate-none"
                />
              ) : (
                <PlugZapIcon aria-hidden="true" />
              )}
              {label}
            </Button>
          );
        })}
      </div>
      {start.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {publishingErrorMessage(start.error)}
        </p>
      ) : null}
    </div>
  );
}

export function PlatformCard({ platform, available, connectedCount }: PlatformCardProps) {
  const Icon = platform.icon;
  const headingId = `platform-${platform.id}-heading`;
  return (
    <li>
      <article
        aria-labelledby={headingId}
        className="flex h-full flex-col gap-4 rounded-lg border bg-surface p-5"
      >
        <header className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-md bg-elevated text-subtle-foreground">
              <Icon aria-hidden="true" className="size-5" />
            </span>
            <div>
              <h3 id={headingId} className="font-medium">
                {platform.name}
              </h3>
              <p className="text-sm text-muted-foreground">{platform.summary}</p>
            </div>
          </div>
          {available ? null : <Badge variant="outline">Coming soon</Badge>}
        </header>
        <p className="text-sm text-subtle-foreground">{platform.access}</p>
        {platform.note === null ? null : (
          <p className="text-sm text-muted-foreground">{platform.note}</p>
        )}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-3">
          {available ? (
            platform.method === "key" && platform.keyForm !== null ? (
              <KeyConnectDialog
                platform={platform}
                keyForm={platform.keyForm}
                trigger={
                  <Button type="button" size="sm">
                    <PlugZapIcon aria-hidden="true" />
                    {`Connect ${platform.name}`}
                  </Button>
                }
              />
            ) : (
              <OAuthButtons platform={platform} />
            )
          ) : (
            <p className="text-sm text-muted-foreground">
              Motionile will let you connect {platform.name} as soon as it is ready.
            </p>
          )}
          {connectedCount > 0 ? (
            <p className="font-mono text-xs text-muted-foreground">
              {connectedText(connectedCount)}
            </p>
          ) : null}
        </div>
      </article>
    </li>
  );
}
