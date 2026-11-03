"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { creditsKeys } from "@/features/credits/query-keys";
import { followPublicationEvents } from "@/features/publishing/api/publication-events.api";
import { usePublication } from "@/features/publishing/hooks/use-publication";
import { publishingKeys } from "@/features/publishing/query-keys";
import {
  applyPublicationEvent,
  isPublicationSettled,
  PUBLICATION_POLL_MS,
} from "@/features/publishing/schemas/publication.schema";
import type {
  Publication,
  PublicationConnection,
} from "@/features/publishing/types/publication.types";

export const usePublicationLive = (publicationId: string) => {
  const client = useQueryClient();
  const [connection, setConnection] = useState<PublicationConnection>("connecting");
  const query = usePublication(publicationId, {
    pollMs: connection === "polling" ? PUBLICATION_POLL_MS : false,
  });
  const settled = query.data !== undefined && isPublicationSettled(query.data);

  useEffect(() => {
    if (settled) {
      return undefined;
    }
    const controller = new AbortController();
    const key = publishingKeys.publication(publicationId);
    void followPublicationEvents(publicationId, {
      signal: controller.signal,
      onState: setConnection,
      onSnapshot: (publication) => {
        client.setQueryData<Publication>(key, publication);
        if (isPublicationSettled(publication)) {
          void client.invalidateQueries({ queryKey: publishingKeys.publicationLists() });
          void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
        }
      },
      onEvent: (event) => {
        client.setQueryData<Publication>(key, (current) =>
          current === undefined ? current : applyPublicationEvent(current, event),
        );
      },
    });
    return () => {
      controller.abort();
    };
  }, [client, publicationId, settled]);

  return { query, connection: settled ? null : connection };
};
