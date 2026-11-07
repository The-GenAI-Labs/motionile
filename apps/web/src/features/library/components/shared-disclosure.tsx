import { SparklesIcon } from "lucide-react";

import {
  CONTENT_CREDENTIALS_NOTE,
  MADE_WITH_AI,
  SHARED_DISCLOSURE,
} from "@/features/library/ai-disclosure";

interface SharedDisclosureProps {
  musicAttribution: string | null | undefined;
}

export function SharedDisclosure({ musicAttribution }: SharedDisclosureProps) {
  return (
    <section aria-labelledby="ai-disclosure-heading" className="space-y-2">
      <h2 id="ai-disclosure-heading" className="flex items-center gap-2 text-base font-semibold">
        <SparklesIcon aria-hidden="true" className="size-4" />
        {MADE_WITH_AI}
      </h2>
      <p className="text-sm text-subtle-foreground">{SHARED_DISCLOSURE}</p>
      <p className="text-xs text-muted-foreground">{CONTENT_CREDENTIALS_NOTE}</p>
      {musicAttribution ? (
        <p className="text-sm text-muted-foreground">Music: {musicAttribution}</p>
      ) : null}
    </section>
  );
}
