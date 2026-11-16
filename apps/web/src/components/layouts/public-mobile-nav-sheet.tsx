"use client";

import Link from "next/link";

import { SiteLogo } from "@/components/layouts/site-logo";
import { buttonVariants } from "@/components/ui/button-variants";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { publicAuthLinks, publicNavigation } from "@/config/navigation";

interface PublicMobileNavSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onClosed: () => void;
}

export function PublicMobileNavSheet({ open, onOpenChange, onClosed }: PublicMobileNavSheetProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="theme-paper bg-ink text-foreground"
        overlayClassName="bg-ink/30"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onClosed();
        }}
      >
        <SheetHeader>
          <SheetTitle asChild>
            <div>
              <SiteLogo />
            </div>
          </SheetTitle>
          <SheetDescription className="sr-only">Site navigation</SheetDescription>
        </SheetHeader>
        <nav aria-label="Mobile" className="px-4">
          <ul className="flex flex-col gap-1">
            {publicNavigation.map((item) => (
              <li key={item.href}>
                <Link
                  href={item.href}
                  onClick={() => {
                    onOpenChange(false);
                  }}
                  className="block rounded-xl px-3 py-2.5 text-lg font-medium text-foreground hover:bg-tint-lime focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
                >
                  {item.title}
                </Link>
              </li>
            ))}
          </ul>
          <div className="mt-6 flex flex-col gap-2 border-t pt-6">
            <Link
              href={publicAuthLinks.getStarted.href}
              prefetch={false}
              onClick={() => {
                onOpenChange(false);
              }}
              className={buttonVariants({ variant: "brand", size: "pill" })}
            >
              {publicAuthLinks.getStarted.title}
            </Link>
            <Link
              href={publicAuthLinks.signIn.href}
              prefetch={false}
              onClick={() => {
                onOpenChange(false);
              }}
              className={buttonVariants({ variant: "glass", size: "pill" })}
            >
              {publicAuthLinks.signIn.title}
            </Link>
          </div>
        </nav>
      </SheetContent>
    </Sheet>
  );
}
