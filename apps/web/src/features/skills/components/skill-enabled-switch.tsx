"use client";

import { toast } from "sonner";

import { Switch } from "@/components/ui/switch";
import { skillErrorMessage } from "@/features/skills/errors";
import { useSetSkillEnabled } from "@/features/skills/hooks/use-skills";

interface SkillEnabledSwitchProps {
  skillId: string;
  name: string;
  enabled: boolean;
}

export function SkillEnabledSwitch({ skillId, name, enabled }: SkillEnabledSwitchProps) {
  const toggle = useSetSkillEnabled();
  return (
    <Switch
      checked={enabled}
      disabled={toggle.isPending}
      aria-label={`Enable ${name}`}
      onCheckedChange={(next) => {
        toggle.mutate(
          { skillId, enabled: next },
          {
            onSuccess: () => {
              toast.success(next ? `${name} is enabled` : `${name} is disabled`);
            },
            onError: (error) => {
              toast.error(skillErrorMessage(error));
            },
          },
        );
      }}
    />
  );
}
