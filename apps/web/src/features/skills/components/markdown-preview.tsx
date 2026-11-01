"use client";

import Markdown from "react-markdown";

interface MarkdownPreviewProps {
  source: string;
  label: string;
}

export default function MarkdownPreview({ source, label }: MarkdownPreviewProps) {
  if (source.trim() === "") {
    return <p className="text-sm text-muted-foreground">Nothing to preview yet.</p>;
  }
  return (
    <article
      aria-label={label}
      className="max-w-none space-y-3 rounded-md border bg-surface p-4 text-sm text-subtle-foreground [&_a]:underline [&_code]:rounded-sm [&_code]:bg-elevated [&_code]:px-1 [&_code]:font-mono [&_h1]:text-xl [&_h1]:font-semibold [&_h1]:text-foreground [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:text-foreground [&_h3]:font-semibold [&_h3]:text-foreground [&_li]:ml-5 [&_ol]:list-decimal [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-elevated [&_pre]:p-3 [&_ul]:list-disc"
    >
      <Markdown>{source}</Markdown>
    </article>
  );
}
