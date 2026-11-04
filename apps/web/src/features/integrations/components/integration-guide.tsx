import Link from "next/link";

import { mcpServerUrl } from "@/features/integrations/mcp-url";
import { MCP_GUIDE_PATH } from "@/features/integrations/schemas/integrations.schema";

export function IntegrationGuide() {
  return (
    <aside
      aria-labelledby="integration-guide-title"
      className="space-y-3 rounded-xl border bg-surface p-6"
    >
      <h2 id="integration-guide-title" className="font-semibold">
        Connect Claude or ChatGPT
      </h2>
      <ol className="list-decimal space-y-1.5 pl-5 text-sm text-subtle-foreground">
        <li>
          In Claude, open Customize, then Connectors, and add a custom connector. In ChatGPT, open
          Plugins and add a custom MCP server.
        </li>
        <li>
          Paste the server address <code className="font-mono text-foreground">{mcpServerUrl}</code>
          .
        </li>
        <li>
          Sign in to Motionile when asked, choose the permissions and a daily credit limit, and
          approve.
        </li>
      </ol>
      <p className="text-sm">
        <Link
          href={MCP_GUIDE_PATH}
          className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        >
          Read the full guide, including plans and troubleshooting
        </Link>
      </p>
    </aside>
  );
}
