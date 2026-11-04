import type { ReactNode } from "react";

import { AdminPublishingNav } from "@/features/admin-publishing/components/admin-publishing-nav";

export default function AdminPublishingLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <div className="space-y-8">
      <AdminPublishingNav />
      {children}
    </div>
  );
}
