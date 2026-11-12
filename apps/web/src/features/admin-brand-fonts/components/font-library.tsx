"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PencilIcon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  adminBrandFontErrorMessage,
  adminBrandFontGuidance,
} from "@/features/admin-brand-fonts/errors";
import { useFontLibrary, useUpdateFont } from "@/features/admin-brand-fonts/hooks/use-font-library";
import {
  FONT_CATEGORIES,
  fontCategoryLabels,
  fontFormSchema,
  type FontFormValues,
  fontFormValues,
  fontScriptLabels,
  hasFontChanges,
  LICENSE_NAME_MAX,
  LICENSE_URL_MAX,
  RESERVED_NAME_MAX,
  SORT_ORDER_MAX,
  toFontUpdate,
  weightsLabel,
} from "@/features/admin-brand-fonts/schemas/admin-brand-fonts.schema";
import type { AdminFont } from "@/features/admin-brand-fonts/types/admin-brand-fonts.types";
import { isHttpsUrl } from "@/features/library/schemas/library.schema";

export function FontEnabledSwitch({ font }: { font: AdminFont }) {
  const update = useUpdateFont(font.key);
  const blocked = font.reservedFontName !== null;
  return (
    <Switch
      checked={font.isEnabled}
      disabled={update.isPending || (blocked && !font.isEnabled)}
      aria-label={`Offer ${font.family}`}
      onCheckedChange={(next) => {
        update.mutate(
          { isEnabled: next },
          {
            onSuccess: () => {
              toast.success(next ? `${font.family} is offered` : `${font.family} is turned off`);
            },
            onError: (error) => {
              toast.error(adminBrandFontErrorMessage(error));
            },
          },
        );
      }}
    />
  );
}

function EditFontForm({ font, onSaved }: { font: AdminFont; onSaved: () => void }) {
  const update = useUpdateFont(font.key);
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<FontFormValues>({
    resolver: zodResolver(fontFormSchema),
    defaultValues: fontFormValues(font),
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    const changes = toFontUpdate(values, font);
    if (!hasFontChanges(changes)) {
      setFailure(adminBrandFontGuidance["font_update_empty"] ?? null);
      return;
    }
    try {
      await update.mutateAsync(changes);
      toast.success(`Saved ${font.family}`);
      onSaved();
    } catch (error) {
      setFailure(adminBrandFontErrorMessage(error));
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="category"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Category</FormLabel>
              <FormControl>
                <NativeSelect {...field}>
                  {FONT_CATEGORIES.map((category) => (
                    <option key={category} value={category}>
                      {fontCategoryLabels[category]}
                    </option>
                  ))}
                </NativeSelect>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="licenseName"
          render={({ field }) => (
            <FormItem>
              <FormLabel>License name</FormLabel>
              <FormControl>
                <Input autoComplete="off" maxLength={LICENSE_NAME_MAX} {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="licenseUrl"
          render={({ field }) => (
            <FormItem>
              <FormLabel>License address</FormLabel>
              <FormControl>
                <Input type="url" autoComplete="off" maxLength={LICENSE_URL_MAX} {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="reservedFontName"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Reserved Font Name (optional)</FormLabel>
              <FormControl>
                <Input autoComplete="off" maxLength={RESERVED_NAME_MAX} {...field} />
              </FormControl>
              <FormDescription>
                A font whose license reserves its name cannot be offered, because Motionile ships
                subsets of it. Setting a name turns the font off.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="sortOrder"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Position in the picker</FormLabel>
              <FormControl>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={SORT_ORDER_MAX}
                  className="font-mono"
                  {...field}
                />
              </FormControl>
              <FormDescription>Lower numbers come first.</FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={update.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={update.isPending} aria-busy={update.isPending}>
            {update.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Save changes
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function EditFontDialog({ font }: { font: AdminFont }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={`Edit ${font.family}`}>
          <PencilIcon aria-hidden="true" /> Edit
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{`Edit ${font.family}`}</DialogTitle>
          <DialogDescription>
            The font files come from the render runtime and cannot be changed here.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <EditFontForm
            font={font}
            onSaved={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

const column = createDataTableColumnHelper<AdminFont>();

const columns = [
  column.display({
    id: "family",
    header: "Font",
    cell: ({ row }) => (
      <div className="flex flex-col">
        <span className="font-medium">{row.original.family}</span>
        <span className="font-mono text-xs text-muted-foreground">
          {`${row.original.sourcePackage}@${row.original.sourceVersion}`}
        </span>
      </div>
    ),
  }),
  column.display({
    id: "category",
    header: "Category",
    cell: ({ row }) => fontCategoryLabels[row.original.category],
  }),
  column.display({
    id: "scripts",
    header: "Scripts",
    cell: ({ row }) => row.original.scripts.map((script) => fontScriptLabels[script]).join(", "),
  }),
  column.display({
    id: "weights",
    header: "Weights",
    cell: ({ row }) => <span className="font-mono text-xs">{weightsLabel(row.original)}</span>,
  }),
  column.display({
    id: "license",
    header: "License",
    cell: ({ row }) =>
      isHttpsUrl(row.original.licenseUrl) ? (
        <a
          href={row.original.licenseUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        >
          {row.original.licenseName}
        </a>
      ) : (
        row.original.licenseName
      ),
  }),
  column.display({
    id: "profiles",
    header: "Profiles using it",
    cell: ({ row }) => <span className="font-mono">{String(row.original.profilesUsing)}</span>,
  }),
  column.display({
    id: "order",
    header: "Position",
    cell: ({ row }) => <span className="font-mono">{String(row.original.sortOrder)}</span>,
  }),
  column.display({
    id: "offered",
    header: "Offered",
    cell: ({ row }) => (
      <div className="flex items-center gap-2">
        <FontEnabledSwitch font={row.original} />
        {row.original.reservedFontName === null ? null : (
          <Badge variant="outline">Reserved name</Badge>
        )}
      </div>
    ),
  }),
  column.display({
    id: "actions",
    header: "Actions",
    cell: ({ row }) => <EditFontDialog font={row.original} />,
  }),
];

export function FontLibrary() {
  const fonts = useFontLibrary();
  if (fonts.isPending) {
    return <Skeleton role="status" aria-label="Loading the font library" className="h-64" />;
  }
  if (fonts.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminBrandFontErrorMessage(fonts.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void fonts.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  const items = fonts.data.items.toSorted(
    (a, b) => a.sortOrder - b.sortOrder || a.family.localeCompare(b.family),
  );
  return (
    <DataTable
      caption="Font library"
      columns={columns}
      data={items}
      getRowId={(font) => font.key}
      emptyState="No fonts are seeded yet. Run the brand font seed after the migrations."
    />
  );
}
