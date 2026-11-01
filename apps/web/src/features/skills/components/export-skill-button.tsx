"use client";

import { DownloadIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { skillErrorMessage } from "@/features/skills/errors";
import { useExportSkill } from "@/features/skills/hooks/use-skills";

interface ExportSkillButtonProps {
  skillId: string;
  slug: string;
  version?: number;
  label?: string;
  size?: "default" | "sm";
}

export function ExportSkillButton({
  skillId,
  slug,
  version,
  label = "Export",
  size = "default",
}: ExportSkillButtonProps) {
  const exporter = useExportSkill();
  return (
    <Button
      variant="outline"
      size={size}
      disabled={exporter.isPending}
      aria-busy={exporter.isPending}
      onClick={() => {
        exporter.mutate(
          { skillId, slug, ...(version === undefined ? {} : { version }) },
          {
            onError: (error) => {
              toast.error(skillErrorMessage(error));
            },
          },
        );
      }}
    >
      <DownloadIcon aria-hidden="true" /> {label}
    </Button>
  );
}
