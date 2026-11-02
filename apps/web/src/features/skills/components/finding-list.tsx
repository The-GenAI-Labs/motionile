import type { Finding } from "@/features/skills/types/skills.types";

interface FindingListProps {
  findings: readonly Finding[];
  label: string;
  tone: "error" | "warning";
}

export function FindingList({ findings, label, tone }: FindingListProps) {
  if (findings.length === 0) {
    return null;
  }
  return (
    <section aria-label={label} className="space-y-2">
      <h3
        className={
          tone === "error" ? "text-sm font-medium text-destructive" : "text-sm font-medium"
        }
      >
        {label} ({findings.length})
      </h3>
      <ul className="space-y-1.5 text-sm">
        {findings.map((finding, index) => (
          <li
            key={`${finding.code}-${finding.path ?? ""}-${String(index)}`}
            className="flex flex-col gap-0.5 rounded-md border bg-surface px-3 py-2"
          >
            <span className={tone === "error" ? "text-destructive" : "text-subtle-foreground"}>
              {finding.message}
            </span>
            <span className="font-mono text-xs text-muted-foreground">
              {finding.path ? `${finding.path} · ` : ""}
              {finding.code}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
