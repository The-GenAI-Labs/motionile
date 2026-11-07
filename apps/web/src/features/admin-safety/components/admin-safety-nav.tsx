"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { isActivePath } from "@/config/navigation";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { cn } from "@/lib/utils/cn";

export const adminSafetyNavigation = [
  { title: "Review queue", href: adminSafetyPaths.root, permission: "safety.review" },
  { title: "Statistics", href: adminSafetyPaths.statistics, permission: "safety.review" },
  { title: "Settings", href: adminSafetyPaths.settings, permission: "safety.settings" },
] as const;

export function AdminSafetyNav() {
  const pathname = usePathname();
  const { can } = usePermissions();
  const items = adminSafetyNavigation.filter((item) => can(item.permission));
  return (
    <nav aria-label="Safety administration">
      <ul className="flex flex-wrap gap-2 border-b pb-3">
        {items.map((item) => {
          const active =
            item.href === adminSafetyPaths.root
              ? pathname === item.href || pathname.startsWith(`${adminSafetyPaths.root}/reviews/`)
              : isActivePath(pathname, item.href, adminSafetyPaths.root);
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "rounded-md px-3 py-2 text-sm text-subtle-foreground hover:bg-elevated hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
                  active && "bg-elevated text-foreground",
                )}
              >
                {item.title}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
