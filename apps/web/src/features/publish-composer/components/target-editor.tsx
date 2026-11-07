"use client";

import { useId } from "react";
import { get, useFormContext, useWatch } from "react-hook-form";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { aspectDescriptions, aspectLabels } from "@/features/library/schemas/library.schema";
import type { AiDisclosure, Aspect } from "@/features/library/types/library.types";
import { ArticleEditor } from "@/features/publish-composer/components/article-editor";
import {
  CharacterCounter,
  countingHints,
} from "@/features/publish-composer/components/character-counter";
import { HashtagField } from "@/features/publish-composer/components/hashtag-field";
import { PreviewCard } from "@/features/publish-composer/components/preview-card";
import { RegenerateControl } from "@/features/publish-composer/components/regenerate-control";
import { DisclosureSetting } from "@/features/publish-composer/components/settings/disclosure-setting";
import { isPrivacyIssue } from "@/features/publish-composer/components/settings/privacy-issues";
import { TargetSettingsPanel } from "@/features/publish-composer/components/target-settings-panel";
import { composedCaption, countText } from "@/features/publish-composer/counting";
import { useGenerateCaption } from "@/features/publish-composer/hooks/use-generate-text";
import type { LimitBlocker } from "@/features/publish-composer/limits";
import type { PlatformRules } from "@/features/publish-composer/rules";
import { controlledSettingKeys } from "@/features/publish-composer/schemas/composer.schema";
import type {
  CaptionDraft,
  ComposerFormValues,
  TargetDisclosure,
  ValidationIssue,
} from "@/features/publish-composer/types/composer.types";
import { ConnectedAvatar } from "@/features/publishing/components/connected-avatar";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";
import { platformInfo } from "@/features/publishing/platforms";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

interface TargetEditorProps {
  index: number;
  account: PublishingAccount;
  rules: PlatformRules;
  limits: AccountLimitsState | undefined;
  blockers: readonly LimitBlocker[];
  jobId: string;
  posters: Readonly<Partial<Record<Aspect, string | null>>>;
  issues: readonly ValidationIssue[];
  jobDisclosure: AiDisclosure;
  disclosure: TargetDisclosure | undefined;
}

function FieldProblem({ id, message }: { id: string; message: string | undefined }) {
  if (message === undefined) {
    return null;
  }
  return (
    <p id={id} role="alert" className="text-sm text-destructive">
      {message}
    </p>
  );
}

export function TargetEditor({
  index,
  account,
  rules,
  limits,
  blockers,
  jobId,
  posters,
  issues,
  jobDisclosure,
  disclosure,
}: TargetEditorProps) {
  const base = useId();
  const { register, setValue, control, formState } = useFormContext<ComposerFormValues>();
  const target = useWatch({ control, name: `targets.${index}` });
  const generate = useGenerateCaption();
  const info = platformInfo[account.platform];
  const shownIssues = issues.filter((issue) => !isPrivacyIssue(issue));
  const accountName = account.displayName ?? account.handle ?? info.name;
  const captionText = composedCaption(rules.kind, target.caption, target.hashtags);
  const captionProblem = (
    get(formState.errors, `targets.${String(index)}.caption`) as { message?: string } | undefined
  )?.message;
  const titleProblem = (
    get(formState.errors, `targets.${String(index)}.title`) as { message?: string } | undefined
  )?.message;
  const hashtagProblem = (
    get(formState.errors, `targets.${String(index)}.hashtags`) as { message?: string } | undefined
  )?.message;
  const articleProblem = (
    get(formState.errors, `targets.${String(index)}.article`) as { message?: string } | undefined
  )?.message;
  const settingErrors = Object.entries(
    (get(formState.errors, `targets.${String(index)}.settings`) ?? {}) as Record<
      string,
      { message?: string } | undefined
    >,
  ).filter(([key]) => !controlledSettingKeys.has(key));
  const hint = countingHints[rules.counting];
  const headingId = `${base}-heading`;
  const captionId = `${base}-caption`;
  const titleId = `${base}-title`;

  const applyCaption = (draft: CaptionDraft) => {
    const options = { shouldDirty: true } as const;
    setValue(`targets.${index}.caption`, draft.caption, options);
    setValue(`targets.${index}.hashtags`, draft.hashtags, options);
    if (rules.titleMax !== null && draft.title !== null) {
      setValue(`targets.${index}.title`, draft.title, options);
    }
  };

  const writeCaption = async (instructions: string | null): Promise<boolean> => {
    try {
      applyCaption(await generate.mutateAsync({ jobId, platform: account.platform, instructions }));
      return true;
    } catch {
      return false;
    }
  };

  return (
    <section
      aria-labelledby={headingId}
      className="space-y-4 rounded-lg border bg-surface p-4"
      data-testid={`target-${account.platform}`}
    >
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <ConnectedAvatar name={accountName} url={account.avatarUrl} />
          <div>
            <h3 id={headingId} className="text-base font-semibold">
              {info.name}
            </h3>
            <p className="text-sm text-muted-foreground">{accountName}</p>
          </div>
        </div>
        {rules.kind === "video" ? (
          <RegenerateControl
            triggerLabel={`Write ${info.name} caption`}
            actionLabel="Write caption"
            isPending={generate.isPending}
            error={generate.error}
            onGenerate={writeCaption}
          />
        ) : null}
      </header>
      {shownIssues.length === 0 ? null : (
        <ul
          aria-label={`Problems with ${info.name}`}
          className="space-y-1 rounded-md border border-destructive/50 bg-destructive/10 p-3 text-sm"
        >
          {shownIssues.map((issue) => (
            <li
              key={`${issue.code}-${issue.field ?? ""}`}
              className={issue.severity === "error" ? "text-destructive" : "text-muted-foreground"}
            >
              {issue.severity === "error" ? "" : "Note: "}
              {issue.message}
            </li>
          ))}
        </ul>
      )}
      {settingErrors.length === 0 ? null : (
        <div className="space-y-1 text-sm">
          {settingErrors.map(([key, error]) => (
            <p key={key} role="alert" className="text-destructive">
              {error?.message}
            </p>
          ))}
        </div>
      )}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_15rem]">
        <div className="space-y-4">
          {rules.aspects.length > 1 ? (
            <div className="space-y-2">
              <Label htmlFor={`${base}-aspect`}>Video version</Label>
              <NativeSelect
                id={`${base}-aspect`}
                value={target.aspect}
                onChange={(event) => {
                  setValue(`targets.${index}.aspect`, event.target.value as Aspect, {
                    shouldDirty: true,
                  });
                }}
              >
                {rules.aspects.map((aspect) => (
                  <option key={aspect} value={aspect}>
                    {`${aspectLabels[aspect]} ${aspectDescriptions[aspect].toLowerCase()}`}
                  </option>
                ))}
              </NativeSelect>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {`${info.name} uses the ${aspectLabels[target.aspect]} ${aspectDescriptions[target.aspect].toLowerCase()} version.`}
            </p>
          )}
          {rules.titleMax === null ? null : (
            <div className="space-y-2">
              <Label htmlFor={titleId}>{rules.titleLabel}</Label>
              <Input
                id={titleId}
                autoComplete="off"
                aria-invalid={titleProblem !== undefined}
                aria-describedby={`${titleId}-count${titleProblem === undefined ? "" : ` ${titleId}-message`}`}
                {...register(`targets.${index}.title`)}
              />
              <CharacterCounter
                id={`${titleId}-count`}
                used={countText(rules.counting, target.title.trim())}
                limit={rules.titleMax}
                method={rules.counting}
              />
              <FieldProblem id={`${titleId}-message`} message={titleProblem} />
            </div>
          )}
          <div className="space-y-2">
            <Label htmlFor={captionId}>{rules.captionLabel}</Label>
            <Textarea
              id={captionId}
              rows={rules.kind === "article" ? 3 : 6}
              aria-invalid={captionProblem !== undefined}
              aria-describedby={`${captionId}-count${captionProblem === undefined ? "" : ` ${captionId}-message`}`}
              {...register(`targets.${index}.caption`)}
            />
            <CharacterCounter
              id={`${captionId}-count`}
              used={countText(rules.counting, captionText)}
              limit={rules.captionMax}
              method={rules.counting}
            />
            {hint === null ? null : <p className="text-xs text-muted-foreground">{hint}</p>}
            <FieldProblem id={`${captionId}-message`} message={captionProblem} />
          </div>
          <div className="space-y-1">
            <HashtagField
              id={`${base}-hashtags`}
              label={rules.kind === "article" ? "Tags" : "Hashtags"}
              prefix={rules.kind === "article" ? "" : "#"}
              max={rules.hashtagMax}
              value={target.hashtags}
              onChange={(next) => {
                setValue(`targets.${index}.hashtags`, next, { shouldDirty: true });
              }}
            />
            <FieldProblem id={`${base}-hashtags-message`} message={hashtagProblem} />
          </div>
          {rules.kind === "article" ? (
            <div className="space-y-1">
              <ArticleEditor
                index={index}
                jobId={jobId}
                platform={account.platform}
                rules={rules}
              />
              <FieldProblem id={`${base}-article-message`} message={articleProblem} />
            </div>
          ) : null}
          <DisclosureSetting
            index={index}
            platform={account.platform}
            jobDisclosure={jobDisclosure}
            view={disclosure}
          />
          <TargetSettingsPanel
            index={index}
            account={account}
            limits={limits}
            issues={issues}
            blockers={blockers
              .filter((blocker) => blocker.kind === "duration")
              .map((blocker) => blocker.message)}
          />
        </div>
        <div>
          <PreviewCard
            platformName={info.name}
            rules={rules}
            aspect={target.aspect}
            posterUrl={posters[target.aspect] ?? null}
            versionReady={target.aspect in posters}
            title={target.title}
            text={captionText}
          />
        </div>
      </div>
    </section>
  );
}
