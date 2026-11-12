import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { PageHeader } from "@/components/shared/page-header";
import { siteConfig } from "@/config/site";
import {
  chatGptSteps,
  claudeIndividualSteps,
  claudeTeamSteps,
  MCP_GUIDE_DESCRIPTION,
  MCP_GUIDE_TITLE,
  mcpFaq,
  troubleshooting,
} from "@/features/integrations/mcp-guide-content";
import { mcpServerUrl } from "@/features/integrations/mcp-url";
import { MCP_GUIDE_PATH } from "@/features/integrations/schemas/integrations.schema";
import { SCOPE_NAMES, scopeDescriptions } from "@/features/integrations/scopes";
import { buildFaqPageJsonLd, JsonLd } from "@/lib/seo/json-ld";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata: Metadata = buildMetadata({
  title: "Claude and ChatGPT integration",
  description: MCP_GUIDE_DESCRIPTION,
  path: MCP_GUIDE_PATH,
});

const linkClassName =
  "rounded-sm text-foreground underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

function GuideSection({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={`${id}-title`} className="flex scroll-mt-24 flex-col gap-4" id={id}>
      <h2 id={`${id}-title`} className="text-2xl font-semibold tracking-tight">
        {title}
      </h2>
      <div className="flex flex-col gap-4 text-subtle-foreground">{children}</div>
    </section>
  );
}

function Steps({ steps, label }: { steps: readonly string[]; label: string }) {
  return (
    <ol aria-label={label} className="flex list-decimal flex-col gap-2 pl-6">
      {steps.map((step) => (
        <li key={step}>{step}</li>
      ))}
    </ol>
  );
}

function ServerAddress() {
  return (
    <div className="flex flex-col gap-2 rounded-lg border bg-surface p-4">
      <p className="text-sm font-medium text-foreground">Motionile server address</p>
      <code className="font-mono text-base break-all text-foreground">{mcpServerUrl}</code>
      <p className="text-sm">Paste it exactly as shown, including /mcp at the end.</p>
    </div>
  );
}

export default function McpIntegrationPage() {
  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-14 px-6 py-16 sm:py-24">
      <JsonLd data={buildFaqPageJsonLd(mcpFaq)} />
      <PageHeader
        eyebrow="Integrations"
        title={MCP_GUIDE_TITLE}
        description="Connect Motionile to your AI assistant through the Model Context Protocol (MCP) and make narrated, animated explainer videos without leaving the chat."
      />
      <ServerAddress />
      <GuideSection id="what-it-does" title="What the integration does">
        <p>
          Once connected, your assistant can search the Motionile catalog, estimate the credits a
          video needs, create and follow videos, edit storyboards, manage share links, add knowledge
          sources and memories, and draft publications for your connected accounts. It works in two
          ways:
        </p>
        <ul className="grid gap-4 sm:grid-cols-2">
          <li className="rounded-lg border bg-surface p-5">
            <h3 className="font-medium text-foreground">Motionile AI (recommended)</h3>
            <p className="mt-2 text-sm">
              The assistant hands Motionile your topic and options, and Motionile plans the
              storyboard, writes and voices the narration, animates and renders the video, with your
              skills, memories and sources. This gives the best quality and suits almost everyone.
            </p>
          </li>
          <li className="rounded-lg border bg-surface p-5">
            <h3 className="font-medium text-foreground">Bring your own model</h3>
            <p className="mt-2 text-sm">
              The assistant writes the storyboard and the animated scenes itself, checks them with
              Motionile for free, then asks Motionile to voice and render them. It costs fewer
              credits and gives full creative control, but the result depends on your
              assistant&apos;s model.
            </p>
          </li>
        </ul>
      </GuideSection>
      <GuideSection id="claude" title="Connect from Claude">
        <p>
          Custom connectors work on every Claude plan: Free, Pro, Max, Ultra, Team and Enterprise.
          On the Free plan you can add one custom connector.
        </p>
        <h3 className="font-medium text-foreground">Free, Pro, Max and Ultra</h3>
        <Steps steps={claudeIndividualSteps} label="Steps for Claude Free, Pro, Max and Ultra" />
        <h3 className="font-medium text-foreground">Team and Enterprise</h3>
        <Steps steps={claudeTeamSteps} label="Steps for Claude Team and Enterprise" />
        <p className="text-sm">
          Claude Code and other MCP clients that support remote servers use the same address and
          sign in through your browser.
        </p>
      </GuideSection>
      <GuideSection id="chatgpt" title="Connect from ChatGPT">
        <p>
          Custom MCP servers with full MCP support are available to ChatGPT Business, Enterprise and
          Edu workspaces on ChatGPT on the web. ChatGPT Pro can connect custom servers with read and
          fetch permissions only, so it cannot create videos. On Business workspaces only admins and
          owners can add them, and Enterprise and Edu admins control it with the Create plugins with
          MCPs permission.
        </p>
        <Steps steps={chatGptSteps} label="Steps for ChatGPT" />
      </GuideSection>
      <GuideSection id="permissions" title="Permissions you can grant">
        <p>
          When you connect, Motionile shows the permissions the assistant asks for. Untick any you
          do not want; the assistant only sees the tools those permissions allow.
        </p>
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Motionile permissions for assistants</caption>
            <thead className="bg-surface text-foreground">
              <tr>
                <th scope="col" className="px-4 py-3 font-medium">
                  Permission
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Allows
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Spends credits
                </th>
              </tr>
            </thead>
            <tbody>
              {SCOPE_NAMES.map((scope) => (
                <tr key={scope} className="border-t">
                  <th scope="row" className="px-4 py-3 font-normal text-foreground">
                    {scopeDescriptions[scope].label}
                    <span className="block font-mono text-xs text-muted-foreground">{scope}</span>
                  </th>
                  <td className="px-4 py-3">{scopeDescriptions[scope].allows}</td>
                  <td className="px-4 py-3">
                    {scopeDescriptions[scope].spendsCredits ? "Yes" : "No"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </GuideSection>
      <GuideSection id="limits" title="Daily credit limits">
        <p>
          Every connection has a daily credit limit that you choose when you approve it. The
          assistant must also state the most it is willing to spend on each video; if the estimate
          is higher, or the video would go over your daily limit, nothing is charged and the
          assistant is told why. Change a limit at any time in{" "}
          <Link href="/settings/integrations" className={linkClassName}>
            Settings, Integrations
          </Link>
          .
        </p>
      </GuideSection>
      <GuideSection id="confirmations" title="Confirmations">
        <p>
          Deleting a video, publishing to your accounts and saving a memory never happen without
          your explicit confirmation. Assistants that support it ask you directly and show exactly
          what will happen. Otherwise the assistant gives you a link to a Motionile page where you
          confirm or decline, and nothing happens until you do.
        </p>
      </GuideSection>
      <GuideSection id="troubleshooting" title="Troubleshooting">
        <dl className="flex flex-col gap-4">
          {troubleshooting.map((item) => (
            <div key={item.problem} className="rounded-lg border bg-surface p-4">
              <dt className="font-medium text-foreground">{item.problem}</dt>
              <dd className="mt-1 text-sm">{item.fix}</dd>
            </div>
          ))}
        </dl>
        <p>
          Still stuck?{" "}
          <a href={`mailto:${siteConfig.contact.supportEmail}`} className={linkClassName}>
            Email support
          </a>{" "}
          with the name of your assistant and the error it showed.
        </p>
      </GuideSection>
      <GuideSection id="faq" title="Frequently asked questions">
        <dl className="flex flex-col gap-5">
          {mcpFaq.map((entry) => (
            <div key={entry.question}>
              <dt className="font-medium text-foreground">{entry.question}</dt>
              <dd className="mt-1">{entry.answer}</dd>
            </div>
          ))}
        </dl>
      </GuideSection>
    </div>
  );
}
