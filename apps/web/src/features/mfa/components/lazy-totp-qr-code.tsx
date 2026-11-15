"use client";

import dynamic from "next/dynamic";

export const LazyTotpQrCode = dynamic(
  () => import("@/features/mfa/components/totp-qr-code").then((module) => module.TotpQrCode),
  {
    ssr: false,
    loading: () => (
      <p role="status" className="flex size-52 items-center justify-center rounded-lg border">
        Loading QR code…
      </p>
    ),
  },
);
