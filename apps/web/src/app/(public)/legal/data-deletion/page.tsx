import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { LegalDocument, type LegalSection } from "@/components/shared/legal-document";
import { siteConfig } from "@/config/site";
import { DeletionRequestStatus } from "@/features/publishing/components/deletion-request-status";
import { QueryProvider } from "@/lib/query/query-provider";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata: Metadata = buildMetadata({
  title: "Data Deletion",
  description:
    "How to delete your Motionile account and data, disconnect YouTube, Instagram, Facebook, Threads, LinkedIn, X, TikTok and blog accounts, ask Meta or Google to remove Motionile, and check a deletion request with its confirmation code.",
  path: "/legal/data-deletion",
});

const { name } = siteConfig;
const { entityName, registeredAddress, grievanceOfficerName } = siteConfig.legal;
const { privacyEmail, grievanceEmail } = siteConfig.contact;

const sections: readonly LegalSection[] = [
  {
    id: "scope",
    title: "Scope",
    content: (
      <p>
        This page explains how you can ask {entityName} (&quot;{name}&quot;, &quot;we&quot;,
        &quot;us&quot;) to delete your personal data, and how to remove {name}&apos;s access to
        accounts you connected on other platforms. It forms part of our{" "}
        <Link href="/legal/privacy">Privacy Policy</Link>, which describes your rights as a Data
        Principal under the Digital Personal Data Protection Act, 2023.
      </p>
    ),
  },
  {
    id: "what-you-can-delete",
    title: "What you can delete",
    content: (
      <>
        <p>You can ask us to delete your {name} account and everything linked to it, including:</p>
        <ul>
          <li>your profile, sign-in details and preferences;</li>
          <li>generated videos, storyboards, scripts and narration;</li>
          <li>voice samples, consent recordings and cloned voices;</li>
          <li>
            connected accounts, including the OAuth access and refresh tokens, API keys and
            application passwords we store for them, which we revoke where the platform allows it;
          </li>
          <li>captions and articles generated for publishing, and your publishing history;</li>
          <li>custom skills and the memory you asked us to keep;</li>
          <li>documents and other files you uploaded.</li>
        </ul>
        <p>
          You can also delete individual videos, voices, skills and connected accounts at any time
          without closing your account.
        </p>
      </>
    ),
  },
  {
    id: "how-to-request",
    title: "How to request deletion",
    content: (
      <>
        <p>You can request deletion of your account in either of these ways:</p>
        <ul>
          <li>
            <strong>In the app:</strong> once available, go to{" "}
            <strong>Settings → Account → Delete account</strong> and follow the steps.
          </li>
          <li>
            <strong>By email:</strong> write to{" "}
            <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> from, or quoting, the email
            address registered to your {name} account and ask us to delete it.
          </li>
        </ul>
        <p>
          To protect your account, we confirm your identity before deleting anything, for example by
          sending a one-time code to your registered email address. We never ask for your password.
        </p>
        <p>
          Once your identity is confirmed, we delete or anonymise your personal data within 30 days,
          except the records described in <a href="#what-we-retain">What we retain and why</a>. We
          email you when deletion is complete. Deletion is permanent and cannot be undone. Unused
          credits are forfeited as set out in our <Link href="/legal/terms">Terms of Service</Link>,
          except where a refund is due under our{" "}
          <Link href="/legal/refund-policy">Refund and Cancellation Policy</Link> or applicable law.
        </p>
      </>
    ),
  },
  {
    id: "disconnect-accounts",
    title: "Disconnecting an account in Motionile",
    content: (
      <>
        <p>
          Open <Link href="/settings/connections">Settings → Connections</Link>, find the account
          and choose <strong>Disconnect</strong>, then confirm. Disconnecting does the following
          straight away:
        </p>
        <ul>
          <li>where the platform offers a way to do it, {name} revokes the access it was given;</li>
          <li>
            {name} deletes the encrypted access tokens or API keys it stored for the account, so it
            can no longer read from or publish to it;
          </li>
          <li>
            the account stops being offered when you publish. A short record that a publication was
            sent to that platform stays in your publishing history, without any access, until you
            delete your {name} account.
          </li>
        </ul>
        <p>
          Posts that {name} already published stay on the platform, because they belong to your
          account there. Delete them on the platform itself if you want them gone.
        </p>
      </>
    ),
  },
  {
    id: "connected-platforms",
    title: "Removing Motionile from a connected platform",
    content: (
      <>
        <p>
          You can also remove {name}&apos;s access directly in the platform&apos;s own settings.
          Once access is revoked, {name} can no longer read from or publish to that account and
          shows it as needing to be reconnected. Disconnect it in{" "}
          <Link href="/settings/connections">Settings → Connections</Link> to delete what we stored.
        </p>
        <ul>
          <li>
            <strong>Google, YouTube and Blogger:</strong> open your{" "}
            <a
              href="https://myaccount.google.com/connections"
              target="_blank"
              rel="noopener noreferrer"
            >
              Google security settings
            </a>
            , select {name} under third-party apps and services, and remove its access. Read the{" "}
            <a href="https://policies.google.com/privacy" target="_blank" rel="noopener noreferrer">
              Google Privacy Policy
            </a>{" "}
            to see how Google handles your data.
          </li>
          <li>
            <strong>Facebook:</strong> go to Settings and privacy, Settings, Apps and websites,
            select {name} and choose Remove. You can also tick the option to delete the posts and
            videos {name} published for you, which asks Facebook to send us a data deletion request.
          </li>
          <li>
            <strong>Instagram:</strong> go to Settings, Website permissions, Apps and websites,
            select {name} and remove it, or remove it through the Meta Accounts Centre.
          </li>
          <li>
            <strong>Threads:</strong> go to Settings, Account, Website permissions, select {name}{" "}
            and remove it. Threads can also send us an uninstall or delete notice, which we handle
            in the same way.
          </li>
          <li>
            <strong>LinkedIn:</strong> go to Settings, Data privacy, Permitted services, and remove{" "}
            {name}.
          </li>
          <li>
            <strong>X:</strong> go to Settings and privacy, Security and account access, Apps and
            sessions, Connected apps, select {name} and revoke its permissions.
          </li>
          <li>
            <strong>TikTok:</strong> go to Settings and privacy, Security and permissions, Apps and
            services permissions, select {name} and remove access.
          </li>
          <li>
            <strong>DEV Community, Hashnode, WordPress and Ghost:</strong> delete the API key,
            access token or application password you created for {name} in that service&apos;s own
            settings.
          </li>
        </ul>
        <p>
          Revoking access on a platform does not delete posts already published there, and it does
          not close your {name} account. To delete your account, follow the steps in{" "}
          <a href="#how-to-request">How to request deletion</a>.
        </p>
      </>
    ),
  },
  {
    id: "platform-deletion-requests",
    title: "Deletion requests from Meta, TikTok and Google",
    content: (
      <>
        <p>
          <strong>Meta (Facebook, Instagram and Threads).</strong> When you remove {name} from
          Facebook, Instagram or Threads and ask Meta to delete your data, Meta sends us a signed
          data deletion request. We check the signature, delete or anonymise the personal data we
          hold for that connected account within 30 days, and give Meta a confirmation code and a
          link to this page so you can follow the request. Quote the confirmation code if you
          contact us about it. If you only remove {name} without asking for deletion, Meta tells us
          the app was deauthorised, and we stop using the access we stored for that account.
        </p>
        <p>
          <strong>TikTok.</strong> When you remove {name} in TikTok, TikTok stops accepting the
          access we stored. Disconnect the account in {name} to delete the stored tokens. To ask us
          to delete the rest of your data linked to TikTok, follow{" "}
          <a href="#how-to-request">How to request deletion</a>.
        </p>
        <p>
          <strong>Google and YouTube.</strong> If you remove {name}&apos;s access in the Google
          security settings, {name} can no longer use YouTube or Blogger data for your account. We
          delete the YouTube and Blogger data we stored, including access tokens, when you
          disconnect the account, revoke access or ask us to delete it, within the time the{" "}
          <a
            href="https://developers.google.com/youtube/terms/developer-policies"
            target="_blank"
            rel="noopener noreferrer"
          >
            YouTube API Services Developer Policies
          </a>{" "}
          require. You can also email <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> to ask
          us to delete YouTube data.
        </p>
      </>
    ),
  },
  {
    id: "deletion-status",
    title: "Checking a deletion request",
    content: (
      <>
        <p>
          A data deletion request from a platform comes with a confirmation code. The link the
          platform shows you opens this page with that code, and the code appears below. Keep it: it
          identifies your request if you need to contact us.
        </p>
        <Suspense fallback={null}>
          <QueryProvider>
            <DeletionRequestStatus />
          </QueryProvider>
        </Suspense>
      </>
    ),
  },
  {
    id: "what-we-retain",
    title: "What we retain and why",
    content: (
      <>
        <p>
          Some records must be kept after your account is deleted, and only for the stated purpose:
        </p>
        <ul>
          <li>
            <strong>Invoices, payment and GST records</strong> are kept for 8 years to meet tax and
            accounting obligations under the Central Goods and Services Tax Act, 2017 and the
            Companies Act, 2013.
          </li>
          <li>
            <strong>Credit ledger entries</strong> are kept for the same period to keep our accounts
            consistent, anonymised so they are no longer linked to you.
          </li>
          <li>
            <strong>Security and access logs</strong> are kept for up to 180 days, or longer where
            required by law, to detect and investigate abuse.
          </li>
          <li>
            <strong>Backups</strong> are not edited individually; deleted data rolls off them within
            the backup retention period.
          </li>
        </ul>
        <p>
          We may also keep data where the law requires it, for example to comply with a lawful order
          or to establish, exercise or defend legal claims.
        </p>
      </>
    ),
  },
  {
    id: "grievance-officer",
    title: "Grievance Officer",
    content: (
      <>
        <p>
          If you have a concern about a deletion request or how we handle your personal data,
          contact our Grievance Officer:
        </p>
        <address className="not-italic">
          {grievanceOfficerName}, Grievance Officer
          <br />
          {entityName}, {registeredAddress}
          <br />
          Email: <a href={`mailto:${grievanceEmail}`}>{grievanceEmail}</a>
        </address>
        <p>
          We acknowledge complaints within 48 hours and resolve them within the period prescribed by
          law. If you are not satisfied with our response, you may file a complaint with the Data
          Protection Board of India after exhausting this grievance redressal process.
        </p>
      </>
    ),
  },
];

export default function DataDeletionPage() {
  return (
    <LegalDocument
      title="Data Deletion"
      summary={`How to delete your ${name} account and data, how to remove ${name} from accounts you connected on other platforms, and which records we must keep.`}
      sections={sections}
    />
  );
}
