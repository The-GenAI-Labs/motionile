import { SecuritySettings } from "@/features/auth/components/security-settings";
import { buildMetadata } from "@/lib/seo/metadata";
export const metadata = buildMetadata({
  title: "Security",
  description:
    "Manage your Motionile password, two-step verification, linked accounts and active sessions.",
  path: "/settings/security",
  noIndex: true,
});
export default async function SecurityPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { mfa } = await searchParams;
  return <SecuritySettings mfaEnrollmentRequired={mfa === "enrollment_required"} />;
}
