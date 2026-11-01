"use client";

import { Loader2Icon, UploadIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ValidationReportView } from "@/features/skills/components/validation-report-view";
import { skillErrorMessage } from "@/features/skills/errors";
import { useImportSkill, useValidateArchive } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";
import {
  archiveProblem,
  formatBytes,
  SKILL_MAX_ARCHIVE_ENTRIES,
  SKILL_MAX_TOTAL_BYTES,
} from "@/features/skills/schemas/skills.schema";
import type { ValidationReport } from "@/features/skills/types/skills.types";

const percentOf = (fraction: number): number => Math.round(fraction * 100);

function UploadProgress({ label, fraction }: { label: string; fraction: number }) {
  const percent = percentOf(fraction);
  return (
    <div className="space-y-1">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        className="h-2 w-full overflow-hidden rounded-full bg-elevated"
      >
        <div
          aria-hidden="true"
          className="h-full bg-success transition-[width] motion-reduce:transition-none"
          style={{ width: `${String(percent)}%` }}
        />
      </div>
      <p className="font-mono text-xs text-muted-foreground">{`${String(percent)}%`}</p>
    </div>
  );
}

export function ImportSkill() {
  const router = useRouter();
  const inputId = useId();
  const validate = useValidateArchive();
  const importer = useImportSkill();
  const [file, setFile] = useState<File | null>(null);
  const [fileProblem, setFileProblem] = useState<string | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [fraction, setFraction] = useState(0);
  const [failure, setFailure] = useState<unknown>(null);

  const reset = () => {
    setReport(null);
    setFailure(null);
    setFraction(0);
    validate.reset();
    importer.reset();
  };

  const choose = (selected: File | null) => {
    reset();
    setFile(null);
    setFileProblem(null);
    if (selected === null) {
      return;
    }
    const problem = archiveProblem(selected);
    if (problem !== null) {
      setFileProblem(problem);
      return;
    }
    setFile(selected);
  };

  const check = async () => {
    if (file === null) {
      return;
    }
    reset();
    try {
      setReport(await validate.mutateAsync({ file, onProgress: setFraction }));
    } catch (error) {
      setFailure(error);
    }
  };

  const confirm = async () => {
    if (file === null) {
      return;
    }
    setFailure(null);
    setFraction(0);
    try {
      const result = await importer.mutateAsync({ file, onProgress: setFraction });
      toast.success(`Imported ${result.skill.name}. The safety scan is running.`);
      router.push(skillsPaths.skill(result.skill.id));
    } catch (error) {
      setFailure(error);
    }
  };

  const busy = validate.isPending || importer.isPending;
  return (
    <div className="space-y-6">
      <section aria-labelledby="import-heading" className="space-y-4">
        <h2 id="import-heading" className="text-xl font-semibold">
          Choose an archive
        </h2>
        <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
          <li>
            {`A .zip of at most ${formatBytes(SKILL_MAX_TOTAL_BYTES)} with at most ${String(SKILL_MAX_ARCHIVE_ENTRIES)} entries.`}
          </li>
          <li>SKILL.md sits at the root or inside exactly one top-level folder.</li>
          <li>A scripts/ folder is rejected: Motionile never runs skill files.</li>
        </ul>
        <div className="grid max-w-md gap-2">
          <Label htmlFor={inputId}>Skill archive (.zip)</Label>
          <Input
            id={inputId}
            type="file"
            accept=".zip,application/zip"
            disabled={busy}
            aria-invalid={fileProblem !== null}
            onChange={(event) => {
              choose(event.target.files?.[0] ?? null);
            }}
          />
          {fileProblem === null ? null : (
            <p role="alert" className="text-sm text-destructive">
              {fileProblem}
            </p>
          )}
        </div>
        <Button
          type="button"
          disabled={file === null || busy}
          aria-busy={validate.isPending}
          onClick={() => {
            void check();
          }}
        >
          {validate.isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : (
            <UploadIcon aria-hidden="true" />
          )}
          Check archive
        </Button>
      </section>
      {validate.isPending ? <UploadProgress label="Checking archive" fraction={fraction} /> : null}
      {importer.isPending ? <UploadProgress label="Importing skill" fraction={fraction} /> : null}
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {skillErrorMessage(failure)}
        </p>
      )}
      {report === null ? null : (
        <div className="space-y-4">
          <ValidationReportView report={report} label="Validation report" />
          {report.valid ? (
            <Button
              type="button"
              disabled={importer.isPending}
              aria-busy={importer.isPending}
              onClick={() => {
                void confirm();
              }}
            >
              {importer.isPending ? (
                <Loader2Icon
                  aria-hidden="true"
                  className="animate-spin motion-reduce:animate-none"
                />
              ) : null}
              Import skill
            </Button>
          ) : (
            <p className="text-sm text-muted-foreground">
              Fix these problems in the archive and choose it again. Nothing was saved.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
