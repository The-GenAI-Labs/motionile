"use client";

import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminSupportErrorMessage } from "@/features/admin-support/errors";
import { useMarkMessage, useMessage } from "@/features/admin-support/hooks/use-admin-support";
import { adminSupportPaths } from "@/features/admin-support/paths";
import { contactStatusLabels } from "@/features/admin-support/schemas/admin-support.schema";
import type { ContactMessageDetail } from "@/features/admin-support/types/admin-support.types";
import { formatDateTime } from "@/lib/utils/format";

function MessageActions({ message }: { message: ContactMessageDetail }) {
  const mark = useMarkMessage();
  const [failure, setFailure] = useState<string | null>(null);
  const markAs = (status: "handled" | "spam") => {
    setFailure(null);
    mark.mutate(
      { messageId: message.id, status },
      {
        onError: (error) => {
          setFailure(adminSupportErrorMessage(error));
        },
      },
    );
  };
  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm">
          <a
            href={`mailto:${message.email}?subject=${encodeURIComponent(`Re: ${message.subject}`)}`}
          >
            Reply by email
          </a>
        </Button>
        {message.status === "handled" ? null : (
          <Button
            size="sm"
            disabled={mark.isPending}
            onClick={() => {
              markAs("handled");
            }}
          >
            Mark handled
          </Button>
        )}
        {message.status === "spam" ? null : (
          <Button
            variant="outline"
            size="sm"
            disabled={mark.isPending}
            onClick={() => {
              markAs("spam");
            }}
          >
            Mark as spam
          </Button>
        )}
      </div>
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
    </div>
  );
}

export function MessageDetailView({ messageId }: { messageId: string }) {
  const message = useMessage(messageId);
  if (message.isPending) {
    return <Skeleton role="status" aria-label="Loading the message" className="h-72" />;
  }
  if (message.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminSupportErrorMessage(message.error)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href={adminSupportPaths.root}>Back to the inbox</Link>
        </Button>
      </div>
    );
  }
  const data = message.data;
  return (
    <DetailSection title={data.subject} actions={<MessageActions message={data} />}>
      <Badge variant={data.status === "new" ? "default" : "outline"}>
        {contactStatusLabels[data.status]}
      </Badge>
      <DetailList
        items={[
          { label: "From", value: data.name },
          { label: "Email", value: data.email },
          { label: "Received", value: formatDateTime(data.createdAt) },
          { label: "Signed-in account", value: data.userId ?? "Not signed in" },
          {
            label: "Handled",
            value:
              data.handledAt === null
                ? "Not yet"
                : `${formatDateTime(data.handledAt)}${data.handledBy === null ? "" : ` by ${data.handledBy}`}`,
          },
        ]}
      />
      <div className="space-y-1">
        <h3 className="text-sm font-medium">Message</h3>
        <p className="rounded-md border bg-background p-4 text-sm whitespace-pre-wrap">
          {data.body}
        </p>
      </div>
    </DetailSection>
  );
}
