import { PageHeader } from "@/components/shared/page-header";
import { ApiKeysSection } from "@/features/integrations/components/api-keys-section";
import { ConnectedClients } from "@/features/integrations/components/connected-clients";
import { IntegrationGuide } from "@/features/integrations/components/integration-guide";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Integrations",
  description:
    "Manage the AI assistants connected to your Motionile account, their permissions and daily credit limits, and the API keys you created.",
  path: "/settings/integrations",
  noIndex: true,
});

export default function IntegrationsSettingsPage() {
  return (
    <div className="space-y-10">
      <PageHeader
        title="Integrations"
        description="Use Motionile from Claude, ChatGPT or your own tools. Every connection only gets the permissions you approve."
      />
      <IntegrationGuide />
      <ConnectedClients />
      <ApiKeysSection />
    </div>
  );
}
