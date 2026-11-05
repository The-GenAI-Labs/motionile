"use client";

import { MenuIcon } from "lucide-react";
import dynamic from "next/dynamic";
import { useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button-variants";

const PublicMobileNavSheet = dynamic(
  () =>
    import("@/components/layouts/public-mobile-nav-sheet").then(
      (module) => module.PublicMobileNavSheet,
    ),
  { ssr: false },
);

export function PublicMobileNav() {
  const [open, setOpen] = useState(false);
  const [requested, setRequested] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={buttonVariants({ variant: "ghost", size: "icon", className: "md:hidden" })}
        aria-label="Open menu"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          setRequested(true);
          setOpen(true);
        }}
      >
        <MenuIcon aria-hidden="true" />
      </button>
      {requested ? (
        <PublicMobileNavSheet
          open={open}
          onOpenChange={setOpen}
          onClosed={() => {
            trigger.current?.focus();
          }}
        />
      ) : null}
    </>
  );
}
