import { PageHeader } from "@/components/shared/page-header";
import { ProjectList } from "@/features/studio/components/project-list";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Studio",
  description:
    "Edit your Motionile videos and your own footage on a multi-track timeline, with an assistant that makes changes from chat and exports signed MP4 files.",
  path: "/studio",
  noIndex: true,
});

export default function StudioPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Studio"
        description="Combine your Motionile videos with your own footage, trim, split, title and caption them on a timeline, and ask the assistant to make changes for you."
      />
      <ProjectList />
    </div>
  );
}
