import { hostOf, safeHref } from "@/features/generation/schemas/job-context.schema";
import type { Claim } from "@/features/generation/types/generation.types";

export interface ClaimSourceTitle {
  chunkId: string;
  title: string;
  uri: string | null;
}

interface ClaimsListProps {
  claims: readonly Claim[];
  sceneOrder: readonly string[];
  promotional: boolean;
  sources: readonly ClaimSourceTitle[];
}

const sceneList = (numbers: readonly number[]): string => {
  const labels = numbers.map((value) => String(value));
  if (labels.length === 1) {
    return `scene ${labels.join("")}`;
  }
  return `scenes ${labels.slice(0, -1).join(", ")} and ${labels.at(-1) ?? ""}`;
};

function ClaimSource({ claim, sources }: { claim: Claim; sources: readonly ClaimSourceTitle[] }) {
  if (claim.source === "user_input") {
    return <>What you entered</>;
  }
  const reference = claim.sourceRef ?? null;
  const known = sources.find((source) => source.chunkId === reference) ?? null;
  const href = safeHref(known?.uri ?? reference);
  const label =
    known?.title ??
    (href === null
      ? claim.source === "knowledge_chunk"
        ? "One of your library sources"
        : "A web page found for this video"
      : (hostOf(href) ?? href));
  if (href === null) {
    return <>{label}</>;
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="underline underline-offset-4"
    >
      {label}
    </a>
  );
}

export function ClaimsList({ claims, sceneOrder, promotional, sources }: ClaimsListProps) {
  if (claims.length === 0 && !promotional) {
    return null;
  }
  return (
    <section aria-labelledby="claims-heading" className="space-y-3 rounded-xl border p-4">
      <div className="space-y-1">
        <h3 id="claims-heading" className="text-sm font-medium">
          Claims and their sources
        </h3>
        <p className="text-xs text-muted-foreground">
          Every figure, endorsement and quotation in this video must come from what you entered or
          from a cited source. Motionile refuses claims it cannot trace.
        </p>
      </div>
      {claims.length === 0 ? (
        <p className="text-sm text-subtle-foreground">
          This storyboard states no figures, endorsements or quotations.
        </p>
      ) : (
        <ul className="space-y-2">
          {claims.map((claim) => {
            const numbers = claim.sceneIds
              .map((id) => sceneOrder.indexOf(id) + 1)
              .filter((value) => value > 0)
              .toSorted((left, right) => left - right);
            return (
              <li key={claim.id} className="space-y-1 rounded-lg bg-surface p-3 text-sm">
                <p>{claim.text}</p>
                <p className="text-xs text-subtle-foreground">
                  Source: <ClaimSource claim={claim} sources={sources} />
                  {numbers.length === 0 ? null : `. Used in ${sceneList(numbers)}.`}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
