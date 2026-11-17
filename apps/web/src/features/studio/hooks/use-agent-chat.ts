"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { creditsKeys } from "@/features/credits/query-keys";
import { runAgentTurn } from "@/features/studio/api/studio-events.api";
import { agentFailureMessage, studioErrorMessage } from "@/features/studio/errors";
import type { EditorSession } from "@/features/studio/hooks/use-editor-session";
import { studioKeys } from "@/features/studio/query-keys";
import type { AgentTurnEvent, ChatMessage } from "@/features/studio/types/studio.types";

const NO_CHANGE_SUMMARY = "No changes to the timeline.";

export const applyTurnEvent = (message: ChatMessage, event: AgentTurnEvent): ChatMessage => {
  switch (event.type) {
    case "turn.started":
      return { ...message, creditsReserved: event.creditsReserved };
    case "turn.completed":
      return {
        ...message,
        status: "done",
        text: event.reply,
        summary: event.result === null ? NO_CHANGE_SUMMARY : event.summary,
        steps: event.steps,
        creditsCharged: event.creditsCharged,
        ...(event.result === null ? {} : { revisionNumber: event.result.revision.number }),
      };
    case "turn.failed":
      return {
        ...message,
        status: "failed",
        text: agentFailureMessage(event.code, event.message),
        errorCode: event.code,
      };
  }
};

export const useAgentChat = (
  session: Pick<EditorSession, "projectId" | "flush" | "adopt" | "versionNow">,
) => {
  const client = useQueryClient();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [running, setRunning] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
    },
    [],
  );

  const update = (id: string, change: (message: ChatMessage) => ChatMessage): void => {
    setMessages((current) =>
      current.map((message) => (message.id === id ? change(message) : message)),
    );
  };

  const send = async (text: string): Promise<void> => {
    if (running) {
      return;
    }
    const replyId = crypto.randomUUID();
    setRunning(true);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", text, status: "done" },
      { id: replyId, role: "agent", text: "", status: "pending" },
    ]);
    const controller = new AbortController();
    controllerRef.current = controller;
    try {
      await session.flush();
      const final = await runAgentTurn(
        session.projectId,
        { message: text, baseVersion: session.versionNow() },
        {
          signal: controller.signal,
          onEvent: (event) => {
            update(replyId, (message) => applyTurnEvent(message, event));
          },
        },
      );
      if (final.type === "turn.completed" && final.result !== null) {
        session.adopt(final.result.project);
        client.setQueryData(studioKeys.project(session.projectId), final.result.project);
        void client.invalidateQueries({ queryKey: studioKeys.revisions(session.projectId) });
      }
      if (final.type === "turn.failed" && final.code === "studio_version_conflict") {
        void client.invalidateQueries({ queryKey: studioKeys.project(session.projectId) });
      }
      void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
    } catch (error) {
      if (!controller.signal.aborted) {
        update(replyId, (message) => ({
          ...message,
          status: "failed",
          text: studioErrorMessage(error),
        }));
      }
    } finally {
      controllerRef.current = null;
      setRunning(false);
    }
  };

  return { messages, running, send };
};
