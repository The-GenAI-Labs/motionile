"use client";

import { CopyIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { copyText } from "@/features/share-kit/clipboard";

interface CopyButtonProps {
  value: string;
  label: string;
  success: string;
  disabled?: boolean;
}

export function CopyButton({ value, label, success, disabled = false }: CopyButtonProps) {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={disabled}
      onClick={() => {
        void copyText(value).then((copied) => {
          if (copied) {
            toast.success(success);
          } else {
            toast.error(
              "Copying did not work in this browser. Select the text and copy it by hand.",
            );
          }
        });
      }}
    >
      <CopyIcon aria-hidden="true" /> {label}
    </Button>
  );
}
