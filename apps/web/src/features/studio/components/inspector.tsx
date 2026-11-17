"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { type ReactNode, useId } from "react";
import { type Path, useForm, type UseFormReturn } from "react-hook-form";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import { clipFormEdit, clipFormValues } from "@/features/studio/lib/clip-form";
import {
  type AspectName,
  type Clip,
  TEXT_CLIP_KINDS,
  TIMED_CLIP_KINDS,
  type TimelineFps,
  type Track,
} from "@/features/studio/lib/document";
import {
  canHaveTransition,
  clipLabel,
  findClip,
  trackKindLabels,
  transitionLabels,
} from "@/features/studio/lib/edits";
import {
  clipFormSchema,
  type ClipFormValues,
  trackFormSchema,
  type TrackFormValues,
} from "@/features/studio/schemas/inspector.schema";
import { ASPECT_OPTIONS, aspectLabels, FPS_OPTIONS } from "@/features/studio/schemas/studio.schema";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";

const COLOR_LABELS = {
  text: "White",
  muted: "Grey",
  accent: "Bright white",
  ink: "Black",
  paper: "Paper",
  brand: "Orange",
  lime: "Lime",
  lilac: "Lilac",
  sky: "Sky",
  peach: "Peach",
  sun: "Sun",
} as const;

const FONT_LABELS = { sans: "Sans", mono: "Mono", display: "Display" } as const;
const ALIGN_LABELS = { left: "Left", center: "Centre", right: "Right" } as const;
const BACKGROUND_LABELS = { none: "None", box: "Box", outline: "Outline" } as const;
const WEIGHTS = ["100", "200", "300", "400", "500", "600", "700", "800", "900"] as const;

function Fieldset({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-2 border-t pt-3">
      <legend className="text-xs font-medium tracking-wide text-subtle-foreground uppercase">
        {legend}
      </legend>
      <div className="grid grid-cols-2 gap-2">{children}</div>
    </fieldset>
  );
}

interface FieldProps {
  form: UseFormReturn<ClipFormValues>;
  name: Path<ClipFormValues>;
  label: string;
  commit: () => void;
}

function NumberField({
  form,
  name,
  label,
  commit,
  step,
  min,
  max,
}: FieldProps & { step: number; min: number; max: number }) {
  const id = useId();
  const error = form.formState.errors[name]?.message;
  return (
    <div className="space-y-1">
      <Label htmlFor={id} className="text-xs">
        {label}
      </Label>
      <Input
        id={id}
        type="number"
        inputMode="decimal"
        step={step}
        min={min}
        max={max}
        className="h-8 font-mono text-xs"
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={error === undefined ? undefined : `${id}-error`}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            commit();
          }
        }}
        {...form.register(name, { valueAsNumber: true, onBlur: commit })}
      />
      {error === undefined ? null : (
        <p id={`${id}-error`} className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

function SelectField({
  form,
  name,
  label,
  commit,
  options,
}: FieldProps & { options: readonly (readonly [string, string])[] }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <Label htmlFor={id} className="text-xs">
        {label}
      </Label>
      <NativeSelect id={id} className="h-8 text-xs" {...form.register(name, { onChange: commit })}>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </NativeSelect>
    </div>
  );
}

function ClipInspector({ clip, track }: { clip: Clip; track: Track }) {
  const session = useEditorSession();
  const form = useForm<ClipFormValues>({
    resolver: zodResolver(clipFormSchema),
    values: clipFormValues(clip),
    mode: "onBlur",
  });
  const commit = () => {
    void form.handleSubmit((values) => {
      const edit = clipFormEdit(clip, values);
      if (edit !== null) {
        session.edit(edit.ops, edit.summary);
      }
    })();
  };
  const timed = TIMED_CLIP_KINDS.has(clip.kind);
  const textual = TEXT_CLIP_KINDS.has(clip.kind);
  const sounding = timed;
  const visual = clip.kind !== "audio";
  const filtered = clip.kind === "video" || clip.kind === "image";
  const transitionAllowed = canHaveTransition(track, clip);
  const shared = { form, commit };
  const contentId = useId();
  const contentError = form.formState.errors.content?.message;

  return (
    <form
      noValidate
      aria-label="Clip settings"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        commit();
      }}
    >
      <div>
        <h3 className="truncate text-sm font-medium">{clipLabel(clip, session.assets)}</h3>
        <p className="text-xs text-muted-foreground">{`On ${track.name}`}</p>
      </div>
      {track.locked ? (
        <p role="status" className="text-xs text-muted-foreground">
          The track is locked. Unlock it to change this clip.
        </p>
      ) : null}
      <fieldset disabled={track.locked} className="space-y-3">
        <Fieldset legend="Timing">
          <NumberField
            {...shared}
            name="startSeconds"
            label="Start (s)"
            step={0.1}
            min={0}
            max={1800}
          />
          <NumberField
            {...shared}
            name="durationSeconds"
            label="Length (s)"
            step={0.1}
            min={0.05}
            max={1800}
          />
          {timed ? (
            <>
              <NumberField
                {...shared}
                name="inSeconds"
                label="Source in (s)"
                step={0.1}
                min={0}
                max={21600}
              />
              <NumberField {...shared} name="speed" label="Speed" step={0.05} min={0.25} max={4} />
            </>
          ) : null}
          <NumberField
            {...shared}
            name="fadeInSeconds"
            label="Fade in (s)"
            step={0.1}
            min={0}
            max={10}
          />
          <NumberField
            {...shared}
            name="fadeOutSeconds"
            label="Fade out (s)"
            step={0.1}
            min={0}
            max={10}
          />
        </Fieldset>
        {sounding ? (
          <Fieldset legend="Sound">
            <NumberField
              {...shared}
              name="volumePercent"
              label="Volume (%)"
              step={5}
              min={0}
              max={200}
            />
          </Fieldset>
        ) : null}
        {textual ? (
          <fieldset className="space-y-2 border-t pt-3">
            <legend className="text-xs font-medium tracking-wide text-subtle-foreground uppercase">
              Text
            </legend>
            <div className="space-y-1">
              <Label htmlFor={contentId} className="text-xs">
                Words
              </Label>
              <Textarea
                id={contentId}
                rows={2}
                maxLength={500}
                className="text-sm"
                aria-invalid={contentError === undefined ? undefined : true}
                {...form.register("content", { onBlur: commit })}
              />
              {contentError === undefined ? null : (
                <p className="text-xs text-destructive">{contentError}</p>
              )}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <SelectField
                {...shared}
                name="font"
                label="Font"
                options={Object.entries(FONT_LABELS)}
              />
              <NumberField {...shared} name="size" label="Size" step={1} min={8} max={400} />
              <SelectField
                {...shared}
                name="weight"
                label="Weight"
                options={WEIGHTS.map((weight) => [weight, weight] as const)}
              />
              <SelectField
                {...shared}
                name="color"
                label="Colour"
                options={Object.entries(COLOR_LABELS)}
              />
              <SelectField
                {...shared}
                name="align"
                label="Align"
                options={Object.entries(ALIGN_LABELS)}
              />
              <SelectField
                {...shared}
                name="background"
                label="Background"
                options={Object.entries(BACKGROUND_LABELS)}
              />
            </div>
          </fieldset>
        ) : null}
        {visual ? (
          <Fieldset legend="Position">
            <NumberField
              {...shared}
              name="xPercent"
              label="Across (%)"
              step={1}
              min={-100}
              max={200}
            />
            <NumberField
              {...shared}
              name="yPercent"
              label="Down (%)"
              step={1}
              min={-100}
              max={200}
            />
            <NumberField
              {...shared}
              name="scalePercent"
              label="Scale (%)"
              step={5}
              min={5}
              max={400}
            />
            <NumberField
              {...shared}
              name="rotation"
              label="Rotation (°)"
              step={1}
              min={-360}
              max={360}
            />
            <NumberField
              {...shared}
              name="opacityPercent"
              label="Opacity (%)"
              step={5}
              min={0}
              max={100}
            />
          </Fieldset>
        ) : null}
        {filtered ? (
          <Fieldset legend="Colour">
            <NumberField
              {...shared}
              name="brightness"
              label="Brightness"
              step={0.05}
              min={-1}
              max={1}
            />
            <NumberField {...shared} name="contrast" label="Contrast" step={0.05} min={0} max={2} />
            <NumberField
              {...shared}
              name="saturation"
              label="Saturation"
              step={0.05}
              min={0}
              max={3}
            />
          </Fieldset>
        ) : null}
        {textual ? null : (
          <Fieldset legend="Transition in">
            {transitionAllowed || clip.transitionIn !== null ? (
              <>
                <SelectField
                  {...shared}
                  name="transitionKind"
                  label="Kind"
                  options={Object.entries(transitionLabels).filter(
                    ([kind]) => track.kind !== "audio" || kind === "cut" || kind === "crossfade",
                  )}
                />
                <NumberField
                  {...shared}
                  name="transitionSeconds"
                  label="Length (s)"
                  step={0.1}
                  min={0.1}
                  max={5}
                />
              </>
            ) : (
              <p className="col-span-2 text-xs text-muted-foreground">
                Place this clip right after another clip on the same track to add a transition.
              </p>
            )}
          </Fieldset>
        )}
      </fieldset>
    </form>
  );
}

function TrackInspector({ track }: { track: Track }) {
  const session = useEditorSession();
  const nameId = useId();
  const form = useForm<TrackFormValues>({
    resolver: zodResolver(trackFormSchema),
    values: { name: track.name },
  });
  const commitName = () => {
    void form.handleSubmit((values) => {
      const name = values.name.trim();
      if (name !== track.name) {
        session.edit([{ op: "update_track", trackId: track.id, name }], "Renamed a track");
      }
    })();
  };
  const error = form.formState.errors.name?.message;
  const toggle = (
    change: { muted?: boolean; locked?: boolean; hidden?: boolean },
    summary: string,
  ) => {
    session.edit([{ op: "update_track", trackId: track.id, ...change }], summary);
  };
  const switches = [
    { key: "muted", label: "Muted", value: track.muted },
    { key: "locked", label: "Locked", value: track.locked },
    ...(track.kind === "audio" ? [] : [{ key: "hidden", label: "Hidden", value: track.hidden }]),
  ] as const;

  return (
    <form
      noValidate
      aria-label="Track settings"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        commitName();
      }}
    >
      <h3 className="text-sm font-medium">{`${trackKindLabels[track.kind]} track`}</h3>
      <div className="space-y-1">
        <Label htmlFor={nameId} className="text-xs">
          Track name
        </Label>
        <Input
          id={nameId}
          className="h-8 text-sm"
          aria-invalid={error === undefined ? undefined : true}
          {...form.register("name", { onBlur: commitName })}
        />
        {error === undefined ? null : <p className="text-xs text-destructive">{error}</p>}
      </div>
      {switches.map((item) => (
        <div key={item.key} className="flex items-center justify-between gap-2">
          <Label htmlFor={`${nameId}-${item.key}`} className="text-sm">
            {item.label}
          </Label>
          <Switch
            id={`${nameId}-${item.key}`}
            checked={item.value}
            onCheckedChange={(checked) => {
              toggle(
                { [item.key]: checked },
                `${checked ? "Set" : "Cleared"} ${item.label.toLowerCase()} on a track`,
              );
            }}
          />
        </div>
      ))}
    </form>
  );
}

function ProjectInspector() {
  const session = useEditorSession();
  const aspectId = useId();
  const fpsId = useId();
  const document = session.document;
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">Project</h3>
      <p className="text-xs text-muted-foreground">
        Select a clip or a track on the timeline to change its settings.
      </p>
      <div className="space-y-1">
        <Label htmlFor={aspectId} className="text-xs">
          Shape
        </Label>
        <NativeSelect
          id={aspectId}
          className="h-8 text-xs"
          value={document.aspect}
          onChange={(event) => {
            const aspect = ASPECT_OPTIONS.find((item) => item === event.target.value);
            if (aspect !== undefined) {
              session.edit(
                [{ op: "set_project", aspect: aspect satisfies AspectName }],
                `Changed the shape to ${aspect}`,
              );
            }
          }}
        >
          {ASPECT_OPTIONS.map((aspect) => (
            <option key={aspect} value={aspect}>
              {aspectLabels[aspect]}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-1">
        <Label htmlFor={fpsId} className="text-xs">
          Frame rate
        </Label>
        <NativeSelect
          id={fpsId}
          className="h-8 text-xs"
          value={document.fps.toString()}
          onChange={(event) => {
            const fps = FPS_OPTIONS.find((item) => item.toString() === event.target.value);
            if (fps !== undefined) {
              session.edit(
                [{ op: "set_project", fps: fps satisfies TimelineFps }],
                `Changed the frame rate to ${fps.toString()}`,
              );
            }
          }}
        >
          {FPS_OPTIONS.map((fps) => (
            <option key={fps} value={fps.toString()}>
              {`${fps.toString()} frames per second`}
            </option>
          ))}
        </NativeSelect>
      </div>
    </div>
  );
}

export function Inspector() {
  const session = useEditorSession();
  const selection = useStudioEditorStore((state) => state.selection);
  const clipId = selection.clipIds.length === 1 ? selection.clipIds[0] : undefined;
  const found = clipId === undefined ? null : findClip(session.document, clipId);
  const track =
    selection.trackId === null
      ? undefined
      : session.document.tracks.find((item) => item.id === selection.trackId);

  let body: ReactNode;
  if (found !== null) {
    body = <ClipInspector key={found.clip.id} clip={found.clip} track={found.track} />;
  } else if (selection.clipIds.length > 1) {
    body = (
      <p className="text-sm text-muted-foreground">
        {`${selection.clipIds.length.toString()} clips are selected. Select one clip to change its settings.`}
      </p>
    );
  } else if (track !== undefined) {
    body = <TrackInspector key={track.id} track={track} />;
  } else {
    body = <ProjectInspector />;
  }

  return (
    <section
      aria-labelledby="inspector-heading"
      className="flex min-h-0 flex-col border-l bg-surface"
    >
      <h2 id="inspector-heading" className="border-b px-3 py-2 text-sm font-medium">
        Inspector
      </h2>
      <div className="min-h-0 flex-1 overflow-y-auto p-3" data-shortcuts="off">
        {body}
      </div>
    </section>
  );
}
