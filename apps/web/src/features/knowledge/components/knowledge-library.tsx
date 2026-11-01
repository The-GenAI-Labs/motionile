"use client";

import { AddUrlForm } from "@/features/knowledge/components/add-url-form";
import { SourceTable } from "@/features/knowledge/components/source-table";
import { UploadForm } from "@/features/knowledge/components/upload-form";
import { useKnowledgeLimits } from "@/features/knowledge/hooks/use-knowledge-limits";

export function KnowledgeLibrary() {
  const { maxSources } = useKnowledgeLimits();
  return (
    <div className="space-y-10">
      <div className="grid gap-6 lg:grid-cols-2">
        <section
          aria-labelledby="add-page-heading"
          className="space-y-4 rounded-xl border bg-surface p-5"
        >
          <h2 id="add-page-heading" className="text-lg font-semibold">
            Add a web page
          </h2>
          <AddUrlForm />
        </section>
        <section
          aria-labelledby="upload-heading"
          className="space-y-4 rounded-xl border bg-surface p-5"
        >
          <h2 id="upload-heading" className="text-lg font-semibold">
            Upload a document
          </h2>
          <UploadForm />
        </section>
      </div>
      <SourceTable maxSources={maxSources} />
    </div>
  );
}
