import type { Metadata } from "next";

import type { StartIntent } from "@/features/studio/components/create-project-dialog";
import { StudioEditor } from "@/features/studio/components/studio-editor";
import { buildMetadata } from "@/lib/seo/metadata";
import { firstSearchParam, uuidParam } from "@/lib/utils/route-params";

interface StudioProjectPageProps {
  params: Promise<{ projectId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

const DESCRIPTION =
  "Edit a Motionile Studio project: arrange clips on the timeline, preview the result, change clips in the inspector, ask the assistant for edits and export the video.";

export async function generateMetadata({ params }: StudioProjectPageProps): Promise<Metadata> {
  const { projectId } = await params;
  return buildMetadata({
    title: "Studio editor",
    description: DESCRIPTION,
    path: `/studio/${projectId}`,
    noIndex: true,
  });
}

const startIntentOf = (value: string | null): StartIntent | null =>
  value === "import" || value === "upload" ? value : null;

export default async function StudioProjectPage({ params, searchParams }: StudioProjectPageProps) {
  const projectId = uuidParam((await params).projectId);
  const startIntent = startIntentOf(firstSearchParam((await searchParams)["start"]));
  return <StudioEditor projectId={projectId} startIntent={startIntent} />;
}
