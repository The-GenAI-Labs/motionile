import { env } from "@/config/env";

export const deriveMcpServerUrl = (siteUrl: string): string => {
  const host = new URL(siteUrl).hostname.replace(/^www\./, "");
  return `https://mcp.${host}/mcp`;
};

export const mcpServerUrl: string =
  env.NEXT_PUBLIC_MCP_URL ?? deriveMcpServerUrl(env.NEXT_PUBLIC_SITE_URL);
