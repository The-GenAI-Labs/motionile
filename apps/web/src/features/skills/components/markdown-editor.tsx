"use client";

import { markdown } from "@codemirror/lang-markdown";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { Compartment, EditorState, Transaction } from "@codemirror/state";
import { EditorView, type ViewUpdate } from "@codemirror/view";
import { tags } from "@lezer/highlight";
import { minimalSetup } from "codemirror";
import { useEffect, useRef } from "react";

interface MarkdownEditorProps {
  id: string;
  labelledBy: string;
  describedBy?: string | undefined;
  invalid?: boolean | undefined;
  value: string;
  onChange: (value: string) => void;
  onBlur?: (() => void) | undefined;
}

const contentAttributes = new Compartment();

const editorTheme = EditorView.theme(
  {
    "&": {
      backgroundColor: "var(--surface)",
      color: "var(--text)",
      border: "1px solid var(--border)",
      borderRadius: "var(--radius-md)",
      fontSize: "0.875rem",
    },
    "&.cm-focused": { outline: "3px solid var(--ring)", outlineOffset: "0" },
    ".cm-scroller": { fontFamily: "var(--font-mono)", lineHeight: "1.6" },
    ".cm-content": { minHeight: "22rem", padding: "0.75rem 0", caretColor: "var(--accent)" },
    ".cm-line": { padding: "0 0.75rem" },
    ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)" },
    "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground":
      { backgroundColor: "var(--elevated)" },
  },
  { dark: true },
);

const highlightStyle = HighlightStyle.define([
  { tag: tags.heading, color: "var(--text)", fontWeight: "700" },
  { tag: tags.strong, fontWeight: "700" },
  { tag: tags.emphasis, fontStyle: "italic" },
  { tag: tags.link, color: "var(--text-secondary)", textDecoration: "underline" },
  { tag: tags.url, color: "var(--text-secondary)" },
  { tag: tags.monospace, color: "var(--success)" },
  { tag: tags.quote, color: "var(--text-muted)" },
  { tag: tags.processingInstruction, color: "var(--text-muted)" },
  { tag: tags.contentSeparator, color: "var(--text-muted)" },
]);

const isLocalEdit = (update: ViewUpdate): boolean =>
  update.docChanged &&
  !update.transactions.some((transaction) => transaction.annotation(Transaction.remote));

export default function MarkdownEditor({
  id,
  labelledBy,
  describedBy,
  invalid,
  value,
  onChange,
  onBlur,
}: MarkdownEditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const changeHandler = useRef(onChange);
  const blurHandler = useRef(onBlur);

  useEffect(() => {
    changeHandler.current = onChange;
    blurHandler.current = onBlur;
  });

  useEffect(() => {
    const parent = host.current;
    if (parent === null) {
      return undefined;
    }
    const created = new EditorView({
      parent,
      state: EditorState.create({
        extensions: [
          minimalSetup,
          markdown(),
          EditorView.lineWrapping,
          editorTheme,
          syntaxHighlighting(highlightStyle),
          contentAttributes.of([]),
          EditorView.updateListener.of((update) => {
            if (isLocalEdit(update)) {
              changeHandler.current(update.state.doc.toString());
            }
          }),
          EditorView.domEventHandlers({
            blur: () => {
              blurHandler.current?.();
              return false;
            },
          }),
        ],
      }),
    });
    view.current = created;
    return () => {
      created.destroy();
      view.current = null;
    };
  }, []);

  useEffect(() => {
    const current = view.current;
    if (current !== null && current.state.doc.toString() !== value) {
      current.dispatch({
        changes: { from: 0, to: current.state.doc.length, insert: value },
        annotations: [Transaction.remote.of(true), Transaction.addToHistory.of(false)],
      });
    }
  }, [value]);

  useEffect(() => {
    const attributes: Record<string, string> = {
      id,
      "aria-labelledby": labelledBy,
      "aria-multiline": "true",
      "aria-invalid": invalid === true ? "true" : "false",
    };
    if (describedBy !== undefined) {
      attributes["aria-describedby"] = describedBy;
    }
    view.current?.dispatch({
      effects: contentAttributes.reconfigure(EditorView.contentAttributes.of(attributes)),
    });
  }, [id, labelledBy, describedBy, invalid]);

  return <div ref={host} data-slot="markdown-editor" />;
}
