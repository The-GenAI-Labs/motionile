import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { z } from "zod";

import { PublicationDetail } from "@/features/publishing/components/publications/publication-detail";
import { buildMetadata } from "@/lib/seo/metadata";

interface PublicationPageProps {
  params: Promise<{ publicationId: string }>;
}

const DESCRIPTION =
  "Follow your Motionile video as it is posted to each connected platform, open the live posts, retry what failed and resolve unclear outcomes.";

export async function generateMetadata({ params }: PublicationPageProps): Promise<Metadata> {
  const { publicationId } = await params;
  return buildMetadata({
    title: "Publication",
    description: DESCRIPTION,
    path: `/publications/${publicationId}`,
    noIndex: true,
  });
}

export default async function PublicationPage({ params }: PublicationPageProps) {
  const { publicationId } = await params;
  if (!z.uuid().safeParse(publicationId).success) {
    notFound();
  }
  return <PublicationDetail publicationId={publicationId} />;
}
