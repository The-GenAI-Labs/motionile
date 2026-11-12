"use client";

import { ImageOffIcon, Loader2Icon, SearchIcon } from "lucide-react";
import Image from "next/image";
import { type SyntheticEvent, useEffect, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { useChooseStock, useStockSearch } from "@/features/generation/hooks/use-scene-media";
import { safeHref } from "@/features/generation/schemas/job-context.schema";
import {
  orientationOf,
  sceneMediaErrorMessage,
  STOCK_PREVIEW_HOSTS,
  STOCK_QUERY_MAX_CHARS,
  stockKindOf,
  stockQueryFrom,
} from "@/features/generation/schemas/scene-media.schema";
import type {
  MediaRequest,
  StockItem,
  StockOrientation,
  StockQuery,
} from "@/features/generation/types/generation.types";

const orientationChoices = [
  { value: "landscape", label: "Landscape" },
  { value: "portrait", label: "Portrait" },
  { value: "square", label: "Square" },
] as const satisfies readonly { value: StockOrientation; label: string }[];

export const stockProviderLabels = {
  pexels: "Pexels",
  pixabay: "Pixabay",
} as const satisfies Record<StockItem["provider"], string>;

export const isStockPreviewHost = (uri: string): boolean => {
  try {
    return (STOCK_PREVIEW_HOSTS as readonly string[]).includes(new URL(uri).hostname);
  } catch {
    return false;
  }
};

export const usePreviewsBlocked = (): boolean => {
  const [blocked, setBlocked] = useState(false);
  useEffect(() => {
    const onViolation = (event: SecurityPolicyViolationEvent) => {
      if (event.effectiveDirective === "img-src" && isStockPreviewHost(event.blockedURI)) {
        setBlocked(true);
      }
    };
    document.addEventListener("securitypolicyviolation", onViolation);
    return () => {
      document.removeEventListener("securitypolicyviolation", onViolation);
    };
  }, []);
  return blocked;
};

function StockPreview({ item, label }: { item: StockItem; label: string }) {
  const [failed, setFailed] = useState(false);
  const src = safeHref(item.previewUrl);
  if (failed || src === null) {
    return (
      <span className="grid size-full place-items-center gap-1 p-2 text-center text-xs text-muted-foreground">
        <ImageOffIcon aria-hidden="true" className="size-5" />
        Preview not available
      </span>
    );
  }
  return (
    <Image
      src={src}
      alt={label}
      fill
      unoptimized
      sizes="(min-width: 640px) 30vw, 50vw"
      className="object-cover"
      onError={() => {
        setFailed(true);
      }}
    />
  );
}

interface StockPickerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  request: MediaRequest;
  sceneNumber: number;
  onChosen: (item: StockItem) => void;
}

export function StockPicker({
  open,
  onOpenChange,
  request,
  sceneNumber,
  onChosen,
}: StockPickerProps) {
  const kind = stockKindOf(request);
  const [text, setText] = useState(stockQueryFrom(request.description));
  const [query, setQuery] = useState<StockQuery>({
    q: stockQueryFrom(request.description),
    kind,
    orientation: orientationOf(request.aspects),
    page: 1,
  });
  const search = useStockSearch(open ? query : null);
  const choose = useChooseStock();
  const blocked = usePreviewsBlocked();
  const inputId = useId();
  const orientationId = useId();
  const noun = kind === "video" ? "clip" : "photo";

  const submit = (event: SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setQuery((current) => ({ ...current, q: text.trim(), page: 1 }));
  };

  const pick = async (item: StockItem) => {
    try {
      const resolved = await choose.mutateAsync(item);
      onChosen(resolved.item);
      onOpenChange(false);
    } catch {
      return;
    }
  };

  const items = search.data?.items ?? [];
  const links = search.data?.attributionLinks ?? [];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{`Choose a stock ${noun} for scene ${String(sceneNumber)}`}</DialogTitle>
          <DialogDescription>
            Stock media is free and licensed for videos. Motionile downloads your choice, checks it
            and credits the creator.
          </DialogDescription>
        </DialogHeader>
        <form role="search" className="flex flex-wrap items-end gap-3" onSubmit={submit}>
          <div className="min-w-48 flex-1 space-y-1">
            <Label htmlFor={inputId}>Search stock media</Label>
            <Input
              id={inputId}
              value={text}
              maxLength={STOCK_QUERY_MAX_CHARS}
              onChange={(event) => {
                setText(event.target.value);
              }}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor={orientationId}>Orientation</Label>
            <NativeSelect
              id={orientationId}
              value={query.orientation}
              onChange={(event) => {
                const next = orientationChoices.find(
                  (choice) => choice.value === event.target.value,
                );
                if (next !== undefined) {
                  setQuery((current) => ({ ...current, orientation: next.value, page: 1 }));
                }
              }}
            >
              {orientationChoices.map((choice) => (
                <option key={choice.value} value={choice.value}>
                  {choice.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <Button type="submit" variant="outline">
            <SearchIcon aria-hidden="true" /> Search
          </Button>
        </form>
        {query.q.length < 2 ? (
          <p className="text-sm text-subtle-foreground">Type at least 2 characters to search.</p>
        ) : null}
        {blocked ? (
          <div role="status" className="space-y-2 rounded-lg border p-3 text-sm">
            <p>
              Previews are blocked in this tab. Reload the page to show them; your unsaved changes
              are lost when you reload.
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                window.location.reload();
              }}
            >
              Reload page
            </Button>
          </div>
        ) : null}
        <div aria-live="polite" aria-busy={search.isFetching} className="space-y-3">
          {search.isFetching && items.length === 0 ? (
            <p className="flex items-center gap-2 text-sm text-subtle-foreground">
              <Loader2Icon
                aria-hidden="true"
                className="size-4 animate-spin motion-reduce:animate-none"
              />
              Searching stock media
            </p>
          ) : null}
          {search.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {sceneMediaErrorMessage(search.error)}
            </p>
          ) : null}
          {search.isSuccess && items.length === 0 ? (
            <p className="text-sm text-subtle-foreground">
              Nothing matched. Try other words or another orientation.
            </p>
          ) : null}
          {items.length > 0 ? (
            <ul aria-label="Stock results" className="grid gap-3 sm:grid-cols-3">
              {items.map((item) => {
                const page = safeHref(item.pageUrl);
                return (
                  <li
                    key={`${item.provider}-${item.stockId}`}
                    className="space-y-2 rounded-lg border bg-surface p-2"
                  >
                    <span className="relative block aspect-video overflow-hidden rounded-md bg-elevated">
                      <StockPreview item={item} label={item.attribution} />
                    </span>
                    <p className="text-xs text-subtle-foreground">
                      {page === null ? (
                        item.attribution
                      ) : (
                        <a
                          href={page}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="underline underline-offset-4"
                        >
                          {item.attribution}
                        </a>
                      )}
                      {item.durationMs === null || item.durationMs === undefined
                        ? null
                        : ` (${String(Math.round(item.durationMs / 1000))} s)`}
                    </p>
                    <p className="text-xs text-muted-foreground">{item.licenseName}</p>
                    <Button
                      type="button"
                      size="sm"
                      className="w-full"
                      disabled={choose.isPending}
                      onClick={() => {
                        void pick(item);
                      }}
                    >
                      {`Use this ${noun}`}{" "}
                      <span className="sr-only">
                        {`by ${item.authorName} from ${stockProviderLabels[item.provider]}`}
                      </span>
                    </Button>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {choose.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {sceneMediaErrorMessage(choose.error)}
            </p>
          ) : null}
        </div>
        {items.length > 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={query.page <= 1 || search.isFetching}
              onClick={() => {
                setQuery((current) => ({ ...current, page: current.page - 1 }));
              }}
            >
              Previous results
            </Button>
            <span className="font-mono text-xs text-muted-foreground">{`Page ${String(query.page)}`}</span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={query.page >= 20 || search.isFetching}
              onClick={() => {
                setQuery((current) => ({ ...current, page: current.page + 1 }));
              }}
            >
              More results
            </Button>
          </div>
        ) : null}
        {links.length > 0 ? (
          <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-subtle-foreground">
            {links.map((link) => {
              const href = safeHref(link.url);
              return href === null ? (
                <span key={link.provider}>{link.text}</span>
              ) : (
                <a
                  key={link.provider}
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline underline-offset-4"
                >
                  {link.text}
                </a>
              );
            })}
          </p>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
