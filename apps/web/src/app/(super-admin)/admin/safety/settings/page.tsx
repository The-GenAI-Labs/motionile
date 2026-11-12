import { PageHeader } from "@/components/shared/page-header";
import { SafetySettingsPanel } from "@/features/admin-safety/components/safety-settings-form";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Safety settings",
  description:
    "Change the moderation thresholds per category and content, the fail-closed switches and the prompt-injection classifier.",
  path: adminSafetyPaths.settings,
  noIndex: true,
});

export default async function AdminSafetySettingsPage() {
  await requirePermissions(["safety.settings"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Safety settings"
        description="Every change is audited. Check the statistics before and after changing a threshold."
      />
      <SafetySettingsPanel />
    </div>
  );
}
