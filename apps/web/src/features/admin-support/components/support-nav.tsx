import Link from "next/link";

import { adminSupportPaths } from "@/features/admin-support/paths";

const links = [
  { title: "Inbox", href: adminSupportPaths.root },
  { title: "Email suppressions", href: adminSupportPaths.suppressions },
] as const;

export function SupportNav({ current }: { current: "inbox" | "suppressions" }) {
  return (
    <nav aria-label="Support">
      <ul className="flex gap-2 border-b pb-3">
        {links.map((link) => {
          const active = (current === "inbox") === (link.href === adminSupportPaths.root);
          return (
            <li key={link.href}>
              <Link
                href={link.href}
                aria-current={active ? "page" : undefined}
                className="rounded-md px-3 py-2 text-sm hover:bg-elevated focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none aria-[current=page]:bg-elevated"
              >
                {link.title}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
