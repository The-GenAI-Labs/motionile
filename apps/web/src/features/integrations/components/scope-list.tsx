import { scopeLabel } from "@/features/integrations/scopes";

export function ScopeList({ scopes, label }: { scopes: readonly string[]; label: string }) {
  return (
    <ul aria-label={label} className="flex max-w-sm flex-wrap gap-1 whitespace-normal">
      {scopes.map((scope) => (
        <li
          key={scope}
          className="rounded-md border bg-surface px-1.5 py-0.5 text-xs"
          title={scope}
        >
          {scopeLabel(scope)}
        </li>
      ))}
    </ul>
  );
}
