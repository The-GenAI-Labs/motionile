import { notFound } from "next/navigation";

import { PageHeader } from "@/components/shared/page-header";
import { ConfirmationView } from "@/features/mcp-confirmations/components/confirmation-view";
import {
  confirmationPath,
  confirmationTokenSchema,
} from "@/features/mcp-confirmations/schemas/mcp-confirmations.schema";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Confirm an assistant action",
  description:
    "Review exactly what a connected AI assistant asked Motionile to do, then confirm or decline it.",
  path: "/confirm/mcp",
  noIndex: true,
});

export default async function McpConfirmationPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const token = confirmationTokenSchema.safeParse((await params).token);
  if (!token.success) {
    notFound();
  }
  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <PageHeader
        title="Confirm an assistant action"
        description="A connected assistant asked to do something that needs your explicit approval. Nothing happens until you confirm."
      />
      <ConfirmationView key={confirmationPath(token.data)} token={token.data} />
    </div>
  );
}
