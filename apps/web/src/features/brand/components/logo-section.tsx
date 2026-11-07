"use client";

import { ImageIcon, Loader2Icon, Trash2Icon, UploadIcon } from "lucide-react";
import Image from "next/image";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { brandErrorMessage } from "@/features/brand/errors";
import { useDeleteBrandLogo, useUploadBrandLogo } from "@/features/brand/hooks/use-brand-profiles";
import { LOGO_TYPES, logoFileProblem } from "@/features/brand/schemas/brand.schema";
import type { BrandProfile } from "@/features/brand/types/brand.types";
import { safeHref } from "@/features/generation/schemas/job-context.schema";

interface LogoSectionProps {
  profile: BrandProfile | null;
  maxBytes: number;
}

function LogoControls({ profile, maxBytes }: { profile: BrandProfile; maxBytes: number }) {
  const upload = useUploadBrandLogo(profile.id);
  const remove = useDeleteBrandLogo(profile.id);
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const inputId = useId();
  const logo = profile.logo;
  const preview = safeHref(logo?.thumbnailUrl);
  const busy = upload.isPending || remove.isPending;
  const failure = upload.error ?? remove.error;
  return (
    <div className="grid gap-4 sm:grid-cols-[8rem_minmax(0,1fr)]">
      <span className="relative block aspect-square overflow-hidden rounded-lg border bg-elevated">
        {preview === null ? (
          <span className="grid size-full place-items-center text-muted-foreground">
            <ImageIcon aria-hidden="true" className="size-6" />
          </span>
        ) : (
          <Image
            src={preview}
            alt={`Logo of ${profile.name}`}
            fill
            unoptimized
            sizes="8rem"
            className="object-contain p-2"
          />
        )}
      </span>
      <div className="space-y-3">
        <div className="space-y-1">
          <Label htmlFor={inputId}>Logo file</Label>
          <Input
            id={inputId}
            type="file"
            accept={LOGO_TYPES.join(",")}
            aria-invalid={problem !== null}
            onChange={(event) => {
              const chosen = event.target.files?.[0] ?? null;
              setFile(chosen);
              setProblem(chosen === null ? null : logoFileProblem(chosen, maxBytes));
            }}
          />
          <p className="text-xs text-muted-foreground">
            {`PNG or SVG, up to ${String(Math.floor(maxBytes / 1024))} KB. SVG text must be converted to outlines. Logos are scanned and checked before they are used.`}
          </p>
        </div>
        {problem === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        )}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {brandErrorMessage(failure)}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={file === null || problem !== null || busy}
            aria-busy={upload.isPending}
            onClick={() => {
              if (file !== null) {
                upload.mutate(file, {
                  onSuccess: () => {
                    setFile(null);
                  },
                });
              }
            }}
          >
            {upload.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : (
              <UploadIcon aria-hidden="true" />
            )}
            {logo === null ? "Upload logo" : "Replace logo"}
          </Button>
          {logo === null ? null : (
            <Button
              type="button"
              variant="ghost"
              disabled={busy}
              onClick={() => {
                remove.mutate();
              }}
            >
              <Trash2Icon aria-hidden="true" /> Remove logo
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export function LogoSection({ profile, maxBytes }: LogoSectionProps) {
  return (
    <section aria-labelledby="brand-logo-heading" className="space-y-3">
      <h2 id="brand-logo-heading" className="text-lg font-semibold">
        Logo
      </h2>
      {profile === null ? (
        <p className="text-sm text-subtle-foreground">
          Save the profile first, then add a logo. The logo intro and the watermark need one.
        </p>
      ) : (
        <LogoControls profile={profile} maxBytes={maxBytes} />
      )}
    </section>
  );
}
