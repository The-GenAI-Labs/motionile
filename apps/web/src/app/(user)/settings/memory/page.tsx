import { PageHeader } from "@/components/shared/page-header";
import { MemorySettings } from "@/features/memory/components/memory-settings";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Memory",
  description:
    "Choose what Motionile remembers about how you like your explainer videos made: add, edit and delete memories and approve or reject the suggestions it makes.",
  path: "/settings/memory",
  noIndex: true,
});

export default function MemorySettingsPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Memory"
        description="Tell Motionile what to remember so your videos fit you. Only memories you approve are ever used."
      />
      <MemorySettings />
    </div>
  );
}
