"use client";

import { encode } from "uqr";

const QUIET_ZONE_MODULES = 4;

export const qrModulesPath = (modules: readonly (readonly boolean[])[]): string =>
  modules
    .flatMap((row, y) => row.map((dark, x) => (dark ? `M${String(x)} ${String(y)}h1v1h-1z` : "")))
    .join("");

export function TotpQrCode({ uri }: { uri: string }) {
  const { data } = encode(uri, { ecc: "M", border: QUIET_ZONE_MODULES });
  const size = data.length;
  return (
    <svg
      role="img"
      aria-label="QR code to scan with your authenticator app"
      viewBox={`0 0 ${String(size)} ${String(size)}`}
      shapeRendering="crispEdges"
      className="size-52 rounded-lg bg-foreground text-background"
    >
      <path d={qrModulesPath(data)} fill="currentColor" />
    </svg>
  );
}
