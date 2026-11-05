import type { FaqEntry } from "@/lib/seo/json-ld";

export const MCP_GUIDE_TITLE = "Use Motionile from Claude and ChatGPT";

export const MCP_GUIDE_DESCRIPTION =
  "Connect Motionile to Claude or ChatGPT as a custom MCP connector, create narrated explainer videos from your assistant, and control permissions, daily credit limits and confirmations.";

export const claudeIndividualSteps = [
  "In Claude, open Customize, then Connectors.",
  "Choose Add custom connector. In some versions you first choose + Add, then Add custom connector.",
  "Paste the Motionile server address shown on this page, then choose Add.",
  "Choose Connect. Claude opens Motionile: sign in, review the permissions, set a daily credit limit and approve.",
  "In a chat, choose + and then Connectors to turn Motionile on or off for that conversation.",
] as const;

export const claudeTeamSteps = [
  "An Owner opens Organization settings, then Connectors, and chooses Add, then Custom, then Web.",
  "The Owner pastes the Motionile server address and saves the connector.",
  "Each member opens Customize, then Connectors, finds Motionile with the Custom label and chooses Connect.",
  "Each member signs in to their own Motionile account and approves the permissions. Connections are never shared between members.",
] as const;

export const chatGptSteps = [
  "On ChatGPT on the web, open chatgpt.com/plugins and choose +.",
  "Choose Add custom MCP server and give it a name and a short description.",
  "Under Connection, paste the Motionile server address, and choose OAuth as the authentication.",
  "Tick I understand and want to continue, then choose Create as a plugin and review the tools ChatGPT found.",
  "Sign in to Motionile when ChatGPT asks, review the permissions, set a daily credit limit and approve.",
  "Start a new conversation, type @ and pick Motionile.",
] as const;

export const troubleshooting = [
  {
    problem: "Claude says it couldn't reach the MCP server",
    fix: "Check that you pasted the whole address, including /mcp at the end, with no spaces. Motionile must be reachable from the internet, so a local or company-only address does not work.",
  },
  {
    problem: "Authorization with the MCP server failed",
    fix: "Remove the connector and add it again, then finish the Motionile sign-in in the window that opens. If you denied the request or it expired after ten minutes, start again from the assistant.",
  },
  {
    problem: "A tool you expected is missing",
    fix: "The assistant only sees the tools your approved permissions allow. Disconnect it in Settings, Integrations and connect again with the permission ticked. In ChatGPT, refresh the tools from the plugin page.",
  },
  {
    problem: "The assistant says a daily limit was reached",
    fix: "Each connection can spend only the credits you allowed in any 24 hours. Raise the limit in Settings, Integrations, or wait until older spending leaves the window.",
  },
  {
    problem: "The assistant asks you to confirm in Motionile",
    fix: "Some assistants cannot ask you directly. Open the link it gives you, check exactly what will happen and choose Confirm or Decline. Links expire after 30 minutes.",
  },
  {
    problem: "ChatGPT does not offer custom MCP servers",
    fix: "Custom MCP servers are available on ChatGPT on the web for the plans listed above, and a workspace admin may need to allow them. They are not available in the mobile apps.",
  },
] as const;

export const mcpFaq: readonly FaqEntry[] = [
  {
    question: "Does connecting an assistant cost anything?",
    answer:
      "Connecting is free. Videos and publications you make through an assistant spend credits exactly as they do in the Motionile app, and only up to the daily credit limit you set for that connection.",
  },
  {
    question: "Is Motionile listed in the Claude or ChatGPT directories?",
    answer:
      "No. Add Motionile yourself as a custom connector in Claude or as a custom MCP server in ChatGPT, using the server address on this page.",
  },
  {
    question: "Can the assistant see my password or my connected social accounts?",
    answer:
      "No. You sign in on Motionile's own page, and the assistant receives a token limited to the permissions you approved. It never sees your password or the credentials of the platforms you connected.",
  },
  {
    question: "Can an assistant delete or publish without asking me?",
    answer:
      "No. Deleting a video, publishing and saving a memory always need your explicit confirmation, either in the assistant or on a Motionile confirmation page.",
  },
  {
    question: "How do I disconnect an assistant?",
    answer:
      "Open Settings, Integrations in Motionile and choose Disconnect next to the assistant. Its access stops at once. You can also remove the connector in the assistant.",
  },
  {
    question: "Can I use an API key instead of signing in?",
    answer:
      "API keys are for your own scripts and MCP clients that accept a bearer token. Claude and ChatGPT connectors sign in with OAuth instead. Create keys in Settings, Integrations; each key is shown only once.",
  },
];
