"use client";

import { PaletteIcon, PencilIcon, StarIcon, Trash2Icon } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState } from "react";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { EmptyState } from "@/components/shared/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { paletteRoles, roleLabels } from "@/features/brand/contrast";
import { brandErrorMessage } from "@/features/brand/errors";
import {
  useBrandProfiles,
  useDeleteBrandProfile,
  useSetDefaultBrandProfile,
} from "@/features/brand/hooks/use-brand-profiles";
import type { BrandProfile } from "@/features/brand/types/brand.types";

function ProfileCard({ profile }: { profile: BrandProfile }) {
  const makeDefault = useSetDefaultBrandProfile();
  const remove = useDeleteBrandProfile();
  const [confirming, setConfirming] = useState(false);
  const failure = makeDefault.error ?? remove.error;
  return (
    <li className="space-y-3 rounded-xl border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold">
          {profile.name}
          {profile.isDefault ? <Badge variant="secondary">Default</Badge> : null}
        </h2>
        <ul aria-label={`Colours of ${profile.name}`} className="flex gap-1">
          {paletteRoles.map((role) => (
            <li
              key={role}
              title={roleLabels[role]}
              className="size-5 rounded-full border"
              style={{ backgroundColor: profile.palette[role] }}
            >
              <span className="sr-only">{`${roleLabels[role]} ${profile.palette[role]}`}</span>
            </li>
          ))}
        </ul>
      </div>
      {profile.niche === null ? null : (
        <p className="text-sm text-subtle-foreground">{profile.niche}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm">
          <Link href={`/brand/${profile.id}` as Route}>
            <PencilIcon aria-hidden="true" />
            Edit <span className="sr-only">{profile.name}</span>
          </Link>
        </Button>
        {profile.isDefault ? null : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={makeDefault.isPending}
            onClick={() => {
              makeDefault.mutate(profile.id);
            }}
          >
            <StarIcon aria-hidden="true" />
            Make default <span className="sr-only">{profile.name}</span>
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => {
            setConfirming(true);
          }}
        >
          <Trash2Icon aria-hidden="true" />
          Delete <span className="sr-only">{profile.name}</span>
        </Button>
      </div>
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {brandErrorMessage(failure)}
        </p>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Delete ${profile.name}?`}
        description="Videos you already made keep their look. New videos can no longer use this profile, and its logo is deleted."
        confirmLabel="Delete profile"
        destructive
        onConfirm={async () => {
          await remove.mutateAsync(profile.id);
          setConfirming(false);
        }}
      />
    </li>
  );
}

export function BrandProfileList() {
  const profiles = useBrandProfiles();
  if (profiles.isPending) {
    return <Skeleton role="status" aria-label="Loading brand profiles" className="h-40 w-full" />;
  }
  if (profiles.isError) {
    return (
      <div role="alert" className="space-y-2">
        <p className="text-sm text-destructive">{brandErrorMessage(profiles.error)}</p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            void profiles.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  if (profiles.profiles.length === 0) {
    return (
      <EmptyState
        icon={PaletteIcon}
        title="No brand profiles yet"
        description="A brand profile gives every video your colours, fonts, logo, intro, end card and words."
        action={
          <Button asChild>
            <Link href="/brand/new">Create a brand profile</Link>
          </Button>
        }
      />
    );
  }
  return (
    <div className="space-y-4">
      <ul aria-label="Brand profiles" className="grid gap-4 md:grid-cols-2">
        {profiles.profiles.map((profile) => (
          <ProfileCard key={profile.id} profile={profile} />
        ))}
      </ul>
      {profiles.hasNextPage ? (
        <Button
          type="button"
          variant="outline"
          disabled={profiles.isFetchingNextPage}
          onClick={() => {
            void profiles.fetchNextPage();
          }}
        >
          Show more profiles
        </Button>
      ) : null}
    </div>
  );
}
