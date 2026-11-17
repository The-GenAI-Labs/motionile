"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Bot, Loader2Icon, Send, Undo2 } from "lucide-react";
import { useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Textarea } from "@/components/ui/textarea";
import {
  chatFormSchema,
  type ChatFormValues,
  MAX_MESSAGE_CHARS,
} from "@/features/studio/schemas/studio.schema";
import type { ChatMessage } from "@/features/studio/types/studio.types";
import { cn } from "@/lib/utils/cn";

export const SUGGESTIONS = [
  { label: "Add captions", message: "Add captions" },
  { label: "Cut silences", message: "Cut silences" },
  { label: "Make it 9:16", message: "Make it 9:16" },
  { label: "Add a title", message: "Add a title: " },
] as const;

interface ChatPanelProps {
  messages: readonly ChatMessage[];
  running: boolean;
  agentEnabled: boolean;
  turnCredits: number | null;
  currentVersion: number;
  undoPending: boolean;
  onSend: (message: string) => Promise<void>;
  onUndo: () => void;
}

const creditsText = (credits: number): string =>
  `${credits.toString()} ${credits === 1 ? "credit" : "credits"}`;

function AgentReply({
  message,
  currentVersion,
  undoPending,
  onUndo,
}: {
  message: ChatMessage;
  currentVersion: number;
  undoPending: boolean;
  onUndo: () => void;
}) {
  if (message.status === "pending") {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2Icon
          aria-hidden="true"
          className="size-4 animate-spin motion-reduce:animate-none"
        />
        {message.creditsReserved === undefined
          ? "The assistant is starting"
          : `Working on it. Up to ${creditsText(message.creditsReserved)} are held.`}
      </p>
    );
  }
  if (message.status === "failed") {
    return (
      <p role="alert" className="text-sm text-destructive">
        {message.text}
      </p>
    );
  }
  const revision = message.revisionNumber;
  const latest = revision !== undefined && revision === currentVersion;
  return (
    <div className="space-y-2 text-sm">
      <p className="whitespace-pre-wrap">{message.text}</p>
      {message.summary === undefined ? null : (
        <p className="text-subtle-foreground">
          <span className="font-medium text-foreground">Changes: </span>
          {message.summary}
        </p>
      )}
      <p className="font-mono text-xs text-muted-foreground">
        {`Charged ${creditsText(message.creditsCharged ?? 0)}`}
        {message.steps === undefined
          ? ""
          : ` · ${message.steps.toString()} ${message.steps === 1 ? "step" : "steps"}`}
      </p>
      {revision === undefined ? null : (
        <div className="space-y-1">
          <Button
            variant="outline"
            size="sm"
            disabled={!latest || undoPending}
            aria-describedby={latest ? undefined : `undo-note-${message.id}`}
            onClick={onUndo}
          >
            <Undo2 aria-hidden="true" />
            Undo this change
          </Button>
          {latest ? null : (
            <p id={`undo-note-${message.id}`} className="text-xs text-muted-foreground">
              Later edits were made. Use the version history to go back.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export function ChatPanel({
  messages,
  running,
  agentEnabled,
  turnCredits,
  currentVersion,
  undoPending,
  onSend,
  onUndo,
}: ChatPanelProps) {
  const form = useForm<ChatFormValues>({
    resolver: zodResolver(chatFormSchema),
    defaultValues: { message: "" },
  });
  const length = useWatch({ control: form.control, name: "message" }).length;
  const disabled = !agentEnabled || running;

  const send = async (text: string) => {
    form.reset({ message: "" });
    await onSend(text);
  };

  const submit = form.handleSubmit(async (values) => {
    if (!disabled) {
      await send(values.message.trim());
    }
  });

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <header className="flex items-center gap-2 border-b px-4 py-3">
        <Bot aria-hidden="true" className="size-4 text-subtle-foreground" />
        <h2 className="text-sm font-medium">Assistant</h2>
        {turnCredits === null ? null : (
          <p className="ml-auto font-mono text-xs text-muted-foreground">
            {`${creditsText(turnCredits)} per change`}
          </p>
        )}
      </header>
      <div
        role="log"
        aria-live="polite"
        aria-label="Conversation with the assistant"
        className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4"
      >
        {messages.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Ask for an edit in your own words, for example to add a title or to cut the silent
            parts. Every change can be undone.
          </p>
        ) : null}
        {messages.map((message) =>
          message.role === "user" ? (
            <div key={message.id} className="ml-6 rounded-lg bg-elevated px-3 py-2 text-sm">
              <p className="sr-only">You:</p>
              <p className="whitespace-pre-wrap">{message.text}</p>
            </div>
          ) : (
            <div key={message.id} className="mr-6 rounded-lg border px-3 py-2">
              <p className="sr-only">Assistant:</p>
              <AgentReply
                message={message}
                currentVersion={currentVersion}
                undoPending={undoPending}
                onUndo={onUndo}
              />
            </div>
          ),
        )}
      </div>
      <div className="space-y-3 border-t px-4 py-3">
        {agentEnabled ? null : (
          <p role="status" className="text-sm text-muted-foreground">
            The assistant is switched off for now. You can still edit by hand.
          </p>
        )}
        <p id="chat-suggestions-note" className="sr-only">
          A suggestion fills in the message. Check it and send it.
        </p>
        <ul
          aria-label="Suggestions"
          aria-describedby="chat-suggestions-note"
          className="flex flex-wrap gap-2"
        >
          {SUGGESTIONS.map((suggestion) => (
            <li key={suggestion.label}>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={disabled}
                onClick={() => {
                  form.setValue("message", suggestion.message, { shouldDirty: true });
                  form.setFocus("message");
                }}
              >
                {suggestion.label}
              </Button>
            </li>
          ))}
        </ul>
        <Form {...form}>
          <form
            noValidate
            aria-label="Ask the assistant"
            className="space-y-2"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            <FormField
              control={form.control}
              name="message"
              render={({ field }) => (
                <FormItem>
                  <FormLabel className="sr-only">Message the assistant</FormLabel>
                  <FormControl>
                    <Textarea
                      rows={3}
                      maxLength={MAX_MESSAGE_CHARS}
                      placeholder="Describe the change you want"
                      disabled={!agentEnabled}
                      onKeyDown={(event) => {
                        if (
                          event.key === "Enter" &&
                          !event.shiftKey &&
                          !event.nativeEvent.isComposing
                        ) {
                          event.preventDefault();
                          void submit();
                        }
                      }}
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                  <div className="flex items-center justify-between gap-2">
                    <FormDescription
                      className={cn(
                        "font-mono text-xs",
                        length > MAX_MESSAGE_CHARS && "text-destructive",
                      )}
                    >
                      {`${length.toLocaleString("en")} of ${MAX_MESSAGE_CHARS.toLocaleString("en")} characters`}
                    </FormDescription>
                    <Button type="submit" size="sm" disabled={disabled} aria-busy={running}>
                      {running ? (
                        <Loader2Icon
                          aria-hidden="true"
                          className="animate-spin motion-reduce:animate-none"
                        />
                      ) : (
                        <Send aria-hidden="true" />
                      )}
                      Send
                    </Button>
                  </div>
                </FormItem>
              )}
            />
          </form>
        </Form>
      </div>
    </div>
  );
}
