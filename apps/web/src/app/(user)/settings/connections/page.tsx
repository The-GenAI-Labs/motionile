import { PageHeader } from "@/components/shared/page-header";
import { ConnectionsManager } from "@/features/publishing/components/connections-manager";
import { parseCallback } from "@/features/publishing/schemas/publishing.schema";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Connections",
  description:
    "Connect the video, social and blog accounts Motionile publishes to, check that each connection still works and disconnect any account at any time.",
  path: "/settings/connections",
  noIndex: true,
});

interface ConnectionsPageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

export default async function ConnectionsSettingsPage({ searchParams }: ConnectionsPageProps) {
  const callback = parseCallback(await searchParams);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Connections"
        description="Connect the accounts you publish to. Motionile only posts when you press publish, and you can disconnect any account at any time."
      />
      <ConnectionsManager callback={callback} />
    </div>
  );
}
