import { CheckCircle2Icon, TriangleAlertIcon } from "lucide-react";

import { FindingList } from "@/features/skills/components/finding-list";
import { layerLabels } from "@/features/skills/schemas/skills.schema";
import type { ValidationReport } from "@/features/skills/types/skills.types";

interface ValidationReportViewProps {
  report: ValidationReport;
  label: string;
}

export function ValidationReportView({ report, label }: ValidationReportViewProps) {
  return (
    <section aria-label={label} className="space-y-4 rounded-lg border bg-card p-4">
      <p
        role="status"
        className={
          report.valid
            ? "flex items-center gap-2 text-sm font-medium text-success"
            : "flex items-center gap-2 text-sm font-medium text-destructive"
        }
      >
        {report.valid ? (
          <CheckCircle2Icon aria-hidden="true" className="size-4" />
        ) : (
          <TriangleAlertIcon aria-hidden="true" className="size-4" />
        )}
        {report.valid ? "The skill is valid." : "The skill has problems to fix."}
      </p>
      {report.name || report.layer ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {report.name ? (
            <>
              <dt className="text-muted-foreground">Name</dt>
              <dd className="font-mono">{report.name}</dd>
            </>
          ) : null}
          {report.layer ? (
            <>
              <dt className="text-muted-foreground">Layer</dt>
              <dd>{layerLabels[report.layer]}</dd>
            </>
          ) : null}
          <dt className="text-muted-foreground">Files</dt>
          <dd className="font-mono">{report.fileCount}</dd>
        </dl>
      ) : null}
      <FindingList findings={report.errors} label="Errors" tone="error" />
      <FindingList findings={report.warnings} label="Warnings" tone="warning" />
    </section>
  );
}
