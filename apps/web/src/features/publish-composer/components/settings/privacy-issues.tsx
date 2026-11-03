import type { ValidationIssue } from "@/features/publish-composer/types/composer.types";

export const isPrivacyIssue = (issue: ValidationIssue): boolean =>
  issue.field === "settings.privacy_level" || issue.field === "settings.privacy_status";

interface PrivacyIssuesProps {
  id: string;
  issues: readonly ValidationIssue[];
}

export function PrivacyIssues({ id, issues }: PrivacyIssuesProps) {
  const relevant = issues.filter(isPrivacyIssue);
  if (relevant.length === 0) {
    return null;
  }
  return (
    <div id={id} className="space-y-1 text-sm">
      {relevant.map((issue) =>
        issue.severity === "error" ? (
          <p key={`${issue.code}-${issue.field ?? ""}`} role="alert" className="text-destructive">
            {issue.message}
          </p>
        ) : (
          <p
            key={`${issue.code}-${issue.field ?? ""}`}
            role="status"
            className="text-muted-foreground"
          >
            {`Note: ${issue.message}`}
          </p>
        ),
      )}
    </div>
  );
}
