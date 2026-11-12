"use client";

import { MailWarningIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { siteConfig } from "@/config/site";
import { useUserProfile } from "@/features/users/hooks/use-user-settings";

export const EMAIL_SUPPRESSED_MESSAGE =
  "Emails to this address bounced or were marked as spam, so we stopped sending them. Add another email address or contact support.";

export function AccountNotices({ showProfileLink = true }: { showProfileLink?: boolean }) {
  const profile = useUserProfile();
  const notices = profile.data?.notices ?? [];
  if (!notices.includes("email_suppressed")) {
    return null;
  }
  const undeliverable = profile.data?.contacts.filter(
    (contact) => contact.kind === "email" && !contact.deliverable,
  );
  return (
    <section
      role="alert"
      aria-label="We cannot email you"
      className="flex flex-col gap-3 rounded-lg border border-destructive/60 bg-destructive/10 p-4 text-sm sm:flex-row sm:items-start sm:justify-between"
    >
      <div className="flex gap-3">
        <MailWarningIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />
        <div className="space-y-1">
          <p className="font-medium">We cannot email you</p>
          <p>{EMAIL_SUPPRESSED_MESSAGE}</p>
          {undeliverable === undefined || undeliverable.length === 0 ? null : (
            <p className="text-subtle-foreground">
              {`Affected: ${undeliverable.map((contact) => contact.value).join(", ")}`}
            </p>
          )}
        </div>
      </div>
      <div className="flex shrink-0 gap-2">
        {showProfileLink ? (
          <Button asChild size="sm" variant="outline">
            <Link href="/settings/profile">Update contacts</Link>
          </Button>
        ) : null}
        <Button asChild size="sm" variant="ghost">
          <a href={`mailto:${siteConfig.contact.supportEmail}`}>Contact support</a>
        </Button>
      </div>
    </section>
  );
}
