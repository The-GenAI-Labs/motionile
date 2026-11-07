import type { ReactNode } from "react";

import { AdminSafetyNav } from "@/features/admin-safety/components/admin-safety-nav";

export default function AdminSafetyLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <div className="space-y-8">
      <AdminSafetyNav />
      {children}
    </div>
  );
}
