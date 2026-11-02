"use client";

import { SystemSkillCards } from "@/features/skills/components/system-skill-cards";
import { UserSkillsTable } from "@/features/skills/components/user-skills-table";
import { useSkillList } from "@/features/skills/hooks/use-skills";

export function SkillsOverview() {
  const list = useSkillList({});
  return (
    <div className="space-y-10">
      <section aria-labelledby="your-skills-heading" className="space-y-4">
        <h2 id="your-skills-heading" className="text-xl font-semibold">
          Your skills
        </h2>
        <UserSkillsTable
          skills={list.skills}
          isPending={list.isPending}
          error={list.isError ? list.error : null}
          onRetry={() => {
            void list.refetch();
          }}
          hasNextPage={list.hasNextPage}
          isFetchingNextPage={list.isFetchingNextPage}
          fetchNextPage={list.fetchNextPage}
        />
      </section>
      <SystemSkillCards skills={list.system} />
    </div>
  );
}
