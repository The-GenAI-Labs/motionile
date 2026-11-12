"use client";

import { Loader2Icon, PlusIcon, Trash2Icon, Volume2Icon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useFieldArray, type UseFormReturn, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { brandErrorMessage } from "@/features/brand/errors";
import { usePronunciationPreview } from "@/features/brand/hooks/use-pronunciation-preview";
import type { BrandFormValues } from "@/features/brand/schemas/brand.schema";
import { useUserPreferences } from "@/features/users/hooks/use-user-settings";
import { useAllVoices } from "@/features/voices/hooks/use-voices";

type BrandForm = UseFormReturn<BrandFormValues>;

interface Played {
  index: number;
  term: string;
  url: string;
}

function PreviewAudio({ played }: { played: Played }) {
  const audio = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    const element = audio.current;
    if (element === null) {
      return;
    }
    try {
      void element.play().catch(() => undefined);
    } catch {
      return;
    }
  }, [played.url]);
  return (
    <audio
      ref={audio}
      controls
      src={played.url}
      aria-label={`Pronunciation of ${played.term}`}
      className="h-8 w-full"
    />
  );
}

interface PronunciationsSectionProps {
  form: BrandForm;
  maxEntries: number;
}

export function PronunciationsSection({ form, maxEntries }: PronunciationsSectionProps) {
  const { control, register, formState } = form;
  const { fields, append, remove } = useFieldArray({ control, name: "pronunciations" });
  const entries = useWatch({ control, name: "pronunciations" });
  const { voices } = useAllVoices({});
  const preferences = useUserPreferences();
  const preview = usePronunciationPreview();
  const [voiceChoice, setVoiceChoice] = useState<string | null>(null);
  const [played, setPlayed] = useState<Played | null>(null);
  const [pendingIndex, setPendingIndex] = useState<number | null>(null);
  const ready = voices.filter((voice) => voice.status === "ready");
  const preferred = preferences.data?.defaultVoiceId ?? null;
  const voiceId =
    voiceChoice ??
    (ready.some((voice) => voice.id === preferred) ? preferred : null) ??
    ready.find((voice) => voice.kind === "builtin")?.id ??
    null;

  const hear = (index: number) => {
    const entry = entries[index];
    if (entry === undefined || voiceId === null) {
      return;
    }
    const term = entry.term.trim();
    const spokenAs = entry.spokenAs.trim();
    const ipa = entry.ipa.trim();
    if (term === "" || (spokenAs === "" && ipa === "")) {
      return;
    }
    setPendingIndex(index);
    preview.mutate(
      {
        term,
        voiceId,
        ...(spokenAs === "" ? {} : { spokenAs }),
        ...(ipa === "" ? {} : { ipa }),
      },
      {
        onSuccess: (result) => {
          setPlayed({ index, term, url: result.audioUrl });
        },
        onSettled: () => {
          setPendingIndex(null);
        },
      },
    );
  };

  return (
    <section aria-labelledby="brand-pronunciations-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="brand-pronunciations-heading" className="text-lg font-semibold">
          Pronunciations
        </h2>
        <p className="text-xs text-muted-foreground">
          Teach the narrator how to say names and terms. Captions still show the words as written.
        </p>
      </div>
      <div className="max-w-sm space-y-1">
        <Label htmlFor="brand-preview-voice">Preview voice</Label>
        <NativeSelect
          id="brand-preview-voice"
          value={voiceId ?? ""}
          onChange={(event) => {
            setVoiceChoice(event.target.value === "" ? null : event.target.value);
          }}
        >
          {voiceId === null ? <option value="">No voice available</option> : null}
          {ready.map((voice) => (
            <option key={voice.id} value={voice.id}>
              {`${voice.name} (${voice.language})`}
            </option>
          ))}
        </NativeSelect>
      </div>
      {fields.length === 0 ? (
        <p className="text-sm text-subtle-foreground">No pronunciations yet.</p>
      ) : (
        <ol className="space-y-3">
          {fields.map((field, index) => {
            const number = String(index + 1);
            const errors = formState.errors.pronunciations?.[index];
            const entry = entries[index];
            const playable =
              voiceId !== null &&
              entry !== undefined &&
              entry.term.trim() !== "" &&
              (entry.spokenAs.trim() !== "" || entry.ipa.trim() !== "");
            return (
              <li
                key={field.id}
                aria-label={`Pronunciation ${number}`}
                className="space-y-3 rounded-lg border p-3"
              >
                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="space-y-1">
                    <Label htmlFor={`brand-term-${number}`}>{`Term ${number}`}</Label>
                    <Input
                      id={`brand-term-${number}`}
                      aria-invalid={errors?.term !== undefined}
                      {...register(`pronunciations.${index}.term`)}
                    />
                    {errors?.term?.message ? (
                      <p role="alert" className="text-sm text-destructive">
                        {errors.term.message}
                      </p>
                    ) : null}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor={`brand-spoken-${number}`}>{`Term ${number} spoken as`}</Label>
                    <Input
                      id={`brand-spoken-${number}`}
                      aria-invalid={errors?.spokenAs !== undefined}
                      {...register(`pronunciations.${index}.spokenAs`)}
                    />
                    {errors?.spokenAs?.message ? (
                      <p role="alert" className="text-sm text-destructive">
                        {errors.spokenAs.message}
                      </p>
                    ) : null}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor={`brand-ipa-${number}`}>{`Term ${number} IPA (optional)`}</Label>
                    <Input
                      id={`brand-ipa-${number}`}
                      aria-invalid={errors?.ipa !== undefined}
                      {...register(`pronunciations.${index}.ipa`)}
                    />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={!playable || preview.isPending}
                    aria-busy={pendingIndex === index}
                    onClick={() => {
                      hear(index);
                    }}
                  >
                    {pendingIndex === index ? (
                      <Loader2Icon
                        aria-hidden="true"
                        className="animate-spin motion-reduce:animate-none"
                      />
                    ) : (
                      <Volume2Icon aria-hidden="true" />
                    )}
                    Hear it <span className="sr-only">{`for term ${number}`}</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      if (played?.index === index) {
                        setPlayed(null);
                      }
                      remove(index);
                    }}
                  >
                    <Trash2Icon aria-hidden="true" /> {`Remove term ${number}`}
                  </Button>
                </div>
                {played?.index === index ? <PreviewAudio played={played} /> : null}
              </li>
            );
          })}
        </ol>
      )}
      {preview.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {brandErrorMessage(preview.error)}
        </p>
      ) : null}
      {formState.errors.pronunciations?.message ? (
        <p role="alert" className="text-sm text-destructive">
          {formState.errors.pronunciations.message}
        </p>
      ) : null}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={fields.length >= maxEntries}
        onClick={() => {
          append({ term: "", spokenAs: "", ipa: "", caseSensitive: true, wholeWord: true });
        }}
      >
        <PlusIcon aria-hidden="true" /> Add pronunciation
      </Button>
    </section>
  );
}
