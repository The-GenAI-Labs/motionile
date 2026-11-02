"use client";

import { useState } from "react";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { skillErrorMessage } from "@/features/skills/errors";
import { useSkillVersion } from "@/features/skills/hooks/use-skills";
import { diffLines, diffSummary } from "@/features/skills/lib/line-diff";
import type { DiffLine, SkillVersion } from "@/features/skills/types/skills.types";

const lineStyles = {
  same: "text-subtle-foreground",
  added: "bg-success/15 text-success",
  removed: "bg-destructive/20 text-destructive",
} as const satisfies Record<DiffLine["kind"], string>;

const lineMarkers = { same: " ", added: "+", removed: "-" } as const satisfies Record<
  DiffLine["kind"],
  string
>;

const lineLabels = {
  same: "unchanged",
  added: "added",
  removed: "removed",
} as const satisfies Record<DiffLine["kind"], string>;

export function DiffView({ lines }: { lines: readonly DiffLine[] }) {
  const summary = diffSummary(lines);
  if (summary.added === 0 && summary.removed === 0) {
    return <p className="text-sm text-muted-foreground">The two bodies are identical.</p>;
  }
  return (
    <div className="space-y-2">
      <p className="font-mono text-sm">
        {summary.added} added, {summary.removed} removed
      </p>
      <ol
        aria-label="Line differences"
        className="overflow-x-auto rounded-md border bg-surface font-mono text-xs"
      >
        {lines.map((line, index) => (
          <li
            key={`${String(index)}-${String(line.oldNumber)}-${String(line.newNumber)}`}
            className={`flex gap-3 px-3 py-0.5 whitespace-pre-wrap ${lineStyles[line.kind]}`}
          >
            <span aria-hidden="true" className="w-8 shrink-0 text-right text-muted-foreground">
              {line.oldNumber ?? ""}
            </span>
            <span aria-hidden="true" className="w-8 shrink-0 text-right text-muted-foreground">
              {line.newNumber ?? ""}
            </span>
            <span aria-hidden="true">{lineMarkers[line.kind]}</span>
            <span className="sr-only">{lineLabels[line.kind]}: </span>
            <span>{line.text}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

interface VersionSelectProps {
  id: string;
  label: string;
  value: number;
  versions: readonly SkillVersion[];
  onChange: (version: number) => void;
}

function VersionSelect({ id, label, value, versions, onChange }: VersionSelectProps) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        id={id}
        value={String(value)}
        onChange={(event) => {
          onChange(Number(event.target.value));
        }}
      >
        {versions.map((version) => (
          <option key={version.version} value={String(version.version)}>
            {`Version ${String(version.version)}`}
          </option>
        ))}
      </NativeSelect>
    </div>
  );
}

interface VersionDiffProps {
  skillId: string;
  versions: readonly SkillVersion[];
}

export function VersionDiff({ skillId, versions }: VersionDiffProps) {
  const newest = versions[0]?.version ?? 1;
  const previous = versions[1]?.version ?? newest;
  const [fromVersion, setFromVersion] = useState(previous);
  const [toVersion, setToVersion] = useState(newest);
  const before = useSkillVersion(skillId, fromVersion);
  const after = useSkillVersion(skillId, toVersion);
  const failure = before.error ?? after.error;
  return (
    <section aria-labelledby="diff-heading" className="space-y-4">
      <h2 id="diff-heading" className="text-xl font-semibold">
        Compare versions
      </h2>
      <div className="flex flex-wrap gap-4">
        <VersionSelect
          id="diff-from"
          label="From version"
          value={fromVersion}
          versions={versions}
          onChange={setFromVersion}
        />
        <VersionSelect
          id="diff-to"
          label="To version"
          value={toVersion}
          versions={versions}
          onChange={setToVersion}
        />
      </div>
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {skillErrorMessage(failure)}
        </p>
      )}
      {before.data !== undefined && after.data !== undefined ? (
        <DiffView lines={diffLines(before.data.body, after.data.body)} />
      ) : null}
      {failure === null && (before.data === undefined || after.data === undefined) ? (
        <LoadingSpinner label="Loading the versions" showLabel />
      ) : null}
    </section>
  );
}
