import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { z } from "zod";

import { Composer } from "@/features/publish-composer/components/composer";
import { buildMetadata } from "@/lib/seo/metadata";

interface PublishPageProps {
  params: Promise<{ jobId: string }>;
}

const DESCRIPTION =
  "Choose the accounts to publish your Motionile video to, edit the caption and settings for each platform, check the cost and publish now or schedule it.";

export async function generateMetadata({ params }: PublishPageProps): Promise<Metadata> {
  const { jobId } = await params;
  return buildMetadata({
    title: "Publish your video",
    description: DESCRIPTION,
    path: `/publish/${jobId}`,
    noIndex: true,
  });
}

export default async function PublishPage({ params }: PublishPageProps) {
  const { jobId } = await params;
  if (!z.uuid().safeParse(jobId).success) {
    notFound();
  }
  return <Composer jobId={jobId} />;
}
