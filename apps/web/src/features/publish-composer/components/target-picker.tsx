"use client";

import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { MAX_TARGETS } from "@/features/publish-composer/schemas/composer.schema";
import type { PlatformEntry } from "@/features/publish-composer/types/composer.types";
import {
  platformKindDescriptions,
  platformKindLabels,
  platformKinds,
  platformsOfKind,
} from "@/features/publishing/platforms";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

interface TargetPickerProps {
  accounts: readonly PublishingAccount[];
  platforms: readonly PlatformEntry[];
  selected: ReadonlySet<string>;
  onToggle: (account: PublishingAccount, selected: boolean) => void;
}

const accountLabel = (account: PublishingAccount, fallback: string): string =>
  account.displayName ?? account.handle ?? fallback;

export function TargetPicker({ accounts, platforms, selected, onToggle }: TargetPickerProps) {
  const atLimit = selected.size >= MAX_TARGETS;
  return (
    <div className="space-y-6">
      {platformKinds.map((kind) => (
        <section key={kind} aria-labelledby={`picker-${kind}`} className="space-y-3">
          <div>
            <h3 id={`picker-${kind}`} className="text-base font-semibold">
              {platformKindLabels[kind]}
            </h3>
            <p className="text-sm text-muted-foreground">{platformKindDescriptions[kind]}</p>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {platformsOfKind(kind).map((platform) => {
              const available = platforms.find(
                (entry) => entry.platform === platform.id,
              )?.available;
              const owned = accounts.filter((account) => account.platform === platform.id);
              const Icon = platform.icon;
              return (
                <fieldset
                  key={platform.id}
                  disabled={available !== true}
                  className="space-y-2 rounded-lg border bg-surface p-3 disabled:opacity-60"
                >
                  <legend className="flex items-center gap-2 px-1 text-sm font-medium">
                    <Icon aria-hidden="true" className="size-4" />
                    {platform.name}
                    {available === true ? null : <Badge variant="outline">Coming soon</Badge>}
                  </legend>
                  {available !== true ? null : owned.length === 0 ? (
                    <p className="text-sm text-muted-foreground">
                      No account connected.{" "}
                      <Link
                        href="/settings/connections"
                        className="rounded-sm underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
                      >
                        {`Connect ${platform.name}`}
                      </Link>
                    </p>
                  ) : (
                    owned.map((account) => {
                      const id = `picker-${account.id}`;
                      const usable = account.status === "active";
                      const isSelected = selected.has(account.id);
                      return (
                        <div key={account.id} className="flex flex-wrap items-center gap-2">
                          <Checkbox
                            id={id}
                            checked={isSelected}
                            disabled={!usable || (!isSelected && atLimit)}
                            onCheckedChange={(next) => {
                              onToggle(account, next === true);
                            }}
                          />
                          <Label htmlFor={id}>{accountLabel(account, platform.name)}</Label>
                          {usable ? null : (
                            <>
                              <Badge variant="destructive">Needs reconnecting</Badge>
                              <Link
                                href="/settings/connections"
                                aria-label={`Reconnect ${accountLabel(account, platform.name)}`}
                                className="rounded-sm text-sm underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
                              >
                                Reconnect
                              </Link>
                            </>
                          )}
                        </div>
                      );
                    })
                  )}
                </fieldset>
              );
            })}
          </div>
        </section>
      ))}
      {atLimit ? (
        <p role="status" className="text-sm text-muted-foreground">
          {`You can publish to at most ${String(MAX_TARGETS)} accounts at once.`}
        </p>
      ) : null}
    </div>
  );
}
