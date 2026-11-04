"use client";

import { PlusIcon, XIcon } from "lucide-react";
import { type KeyboardEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export const MAX_HASHTAG_CHARS = 100;

export const normalizeHashtag = (raw: string): string =>
  raw.replace(/\s+/g, "").replace(/#/g, "").slice(0, MAX_HASHTAG_CHARS);

interface HashtagFieldProps {
  id: string;
  label: string;
  value: readonly string[];
  max: number | null;
  prefix: string;
  onChange: (next: string[]) => void;
}

export function HashtagField({ id, label, value, max, prefix, onChange }: HashtagFieldProps) {
  const [draft, setDraft] = useState("");
  const full = max !== null && value.length >= max;

  const add = () => {
    const tag = normalizeHashtag(draft);
    setDraft("");
    if (tag === "" || full) {
      return;
    }
    if (value.some((existing) => existing.toLowerCase() === tag.toLowerCase())) {
      return;
    }
    onChange([...value, tag]);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      add();
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        <p className="font-mono text-xs text-muted-foreground">
          {max === null
            ? `${String(value.length)} added`
            : `${String(value.length)} of ${String(max)}`}
        </p>
      </div>
      {value.length === 0 ? null : (
        <ul aria-label={`${label} added`} className="flex flex-wrap gap-2">
          {value.map((tag) => (
            <li
              key={tag}
              className="inline-flex items-center gap-1 rounded-full border bg-surface py-0.5 pr-1 pl-3 text-sm"
            >
              <span>{`${prefix}${tag}`}</span>
              <button
                type="button"
                aria-label={`Remove ${prefix}${tag}`}
                className="inline-flex size-6 items-center justify-center rounded-full outline-none hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring"
                onClick={() => {
                  onChange(value.filter((existing) => existing !== tag));
                }}
              >
                <XIcon aria-hidden="true" className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex gap-2">
        <Input
          id={id}
          value={draft}
          disabled={full}
          maxLength={MAX_HASHTAG_CHARS}
          placeholder={full ? "Limit reached" : "Type a word and press Enter"}
          autoComplete="off"
          onChange={(event) => {
            setDraft(event.target.value);
          }}
          onKeyDown={onKeyDown}
        />
        <Button
          type="button"
          variant="outline"
          disabled={full || draft.trim() === ""}
          onClick={add}
        >
          <PlusIcon aria-hidden="true" /> Add
        </Button>
      </div>
    </div>
  );
}
