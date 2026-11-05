"use client";

import "./globals.css";

import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import Link from "next/link";

import { StatusPage } from "@/components/shared/status-page";
import { buttonVariants } from "@/components/ui/button-variants";
import { useReportError } from "@/lib/error-tracking/use-report-error";

interface GlobalErrorProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function GlobalError({ error, reset }: GlobalErrorProps) {
  useReportError(error);
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <head>
        <title>Something went wrong · Motionile</title>
        <meta name="robots" content="noindex, nofollow" />
      </head>
      <body>
        <StatusPage
          code={error.digest ? `Error reference ${error.digest}` : "Error"}
          title="Something went wrong"
          description="Motionile hit an unexpected error while loading this page. Please try again."
          actions={
            <>
              <button
                type="button"
                className={buttonVariants()}
                onClick={() => {
                  reset();
                }}
              >
                Try again
              </button>
              <Link href="/" className={buttonVariants({ variant: "outline" })}>
                Back to home
              </Link>
            </>
          }
        />
      </body>
    </html>
  );
}
