import { PageHeader } from "@/components/shared/page-header";
import { ClientsManager } from "@/features/admin-integrations/components/clients-manager";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "MCP clients",
  description:
    "Review the MCP clients registered with the Motionile authorization server, verify or block them, and create clients by hand.",
  path: "/admin/integrations",
  noIndex: true,
});

export default async function AdminIntegrationsPage() {
  await requirePermissions(["integrations.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="MCP clients"
        description="Assistants that registered with Motionile or were created here. Blocking a client revokes every connection it has."
      />
      <ClientsManager />
    </div>
  );
}
