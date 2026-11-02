"use client";

import { useSearchParams } from "next/navigation";

import { siteConfig } from "@/config/site";
import { deletionCodeSchema } from "@/features/publishing/schemas/publishing.schema";

const { privacyEmail } = siteConfig.contact;

export function DeletionRequestStatus() {
  const params = useSearchParams();
  const raw = params.get("code");
  if (raw === null) {
    return null;
  }
  const code = deletionCodeSchema.safeParse(raw);
  if (!code.success) {
    return (
      <p role="alert" className="rounded-lg border border-destructive/60 bg-destructive/10 p-4">
        This confirmation code does not look right. Check the link you were given, or email{" "}
        <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> and we will help.
      </p>
    );
  }
  return (
    <section
      aria-label="Deletion request status"
      className="space-y-2 rounded-lg border bg-surface p-4"
    >
      <p>
        Confirmation code: <code className="font-mono text-foreground">{code.data}</code>
      </p>
      <p>
        Keep this code. We delete or anonymise the personal data linked to a deletion request within
        30 days, except the records described under What we retain and why.
      </p>
      <p>
        To check progress, email <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> and quote
        this confirmation code.
      </p>
    </section>
  );
}
