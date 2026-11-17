"use client";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { SHORTCUT_GROUPS } from "@/features/studio/lib/shortcuts";

interface ShortcutsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ShortcutsDialog({ open, onOpenChange }: ShortcutsDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>
            Shortcuts work while the focus is outside a text field.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {SHORTCUT_GROUPS.map((group, index) => (
            <section key={group.title} aria-labelledby={`shortcuts-group-${index.toString()}`}>
              <h3 id={`shortcuts-group-${index.toString()}`} className="mb-1 text-sm font-medium">
                {group.title}
              </h3>
              <dl className="divide-y rounded-md border">
                {group.items.map((item) => (
                  <div
                    key={item.keys}
                    className="flex items-start justify-between gap-4 px-3 py-2 text-sm"
                  >
                    <dt className="font-mono text-xs">
                      <kbd>{item.keys}</kbd>
                    </dt>
                    <dd className="text-right text-subtle-foreground">{item.description}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
