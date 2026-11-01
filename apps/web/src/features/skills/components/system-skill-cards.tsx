import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { layerLabels } from "@/features/skills/schemas/skills.schema";
import type { SystemSkillSummary } from "@/features/skills/types/skills.types";

export function SystemSkillCards({ skills }: { skills: readonly SystemSkillSummary[] }) {
  return (
    <section aria-labelledby="system-skills-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="system-skills-heading" className="text-xl font-semibold">
          Built-in skills
        </h2>
        <p className="text-sm text-muted-foreground">
          Motionile picks these for you. They are read-only and their text is never shown.
        </p>
      </div>
      {skills.length === 0 ? (
        <p className="text-sm text-muted-foreground">No built-in skills are available.</p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {skills.map((skill) => (
            <li key={skill.id}>
              <Card className="h-full">
                <CardHeader>
                  <CardTitle className="flex items-center justify-between gap-2">
                    <h3 className="text-base font-medium">{skill.name}</h3>
                    <Badge variant="outline">{layerLabels[skill.layer]}</Badge>
                  </CardTitle>
                  <CardDescription>{skill.description}</CardDescription>
                </CardHeader>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
