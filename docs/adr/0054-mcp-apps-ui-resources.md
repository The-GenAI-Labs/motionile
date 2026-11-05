# 54. MCP Apps UI resources

- Status: Accepted
- Date: 2026-11-04
- Refines: [ADR 0053](0053-mcp-server-on-the-official-sdk.md)

## Context

Claude (web, desktop, mobile) and ChatGPT render interactive views from MCP servers through the MCP Apps extension `io.modelcontextprotocol/ui` (Stable, 2026-01-26). A view is an HTML document served as a `ui://` resource with MIME `text/html;profile=mcp-app`, linked from a tool's `_meta.ui.resourceUri` (ChatGPT also reads `openai/outputTemplate`), run in a sandboxed iframe whose CSP the host builds from the resource's `_meta.ui.csp`, and connected to the host by a JSON-RPC `postMessage` bridge. Media cookies never reach that sandbox. Claude's design guidance asks views to follow the host's light or dark theme, while Motionile has a single dark theme.

## Decision

- Ship three single-file views: `ui://motionile/video-card@1` (progress, then an inline `<video>` with an aspect switcher), `ui://motionile/storyboard-review@1` (scene list with narration edits and an approve action through `update_storyboard` and `approve_storyboard`) and `ui://motionile/publish-preview@1` (targets, captions and credits with a confirm action through `publish`, whose server-side confirmation rules still apply).
- The documents are self-contained: inline CSS and JavaScript, no external scripts, styles, fonts, frames or images, no comments, DOM built with `textContent`, and only `https://` media URLs accepted.
- The bridge implements `ui/initialize`, `ui/notifications/initialized`, `ui/notifications/tool-result`, `ui/notifications/size-changed` and `tools/call`; `window.openai` is feature-detected for `callTool`, `toolOutput` and `notifyIntrinsicHeight`.
- Every UI resource declares `_meta.ui.csp.resourceDomains` with the media origin only (the CloudFront domain, or the storage origin in presigned mode), no `connectDomains` and no `frameDomains`. Playable media comes from `MediaDelivery` signed URLs in the structured result.
- Tools always return a text summary, the structured result and `resource_link` blocks, so clients without the extension (and legacy stateless connections, whose capabilities the server cannot see) keep working.
- The views use Motionile's dark palette as CSS variables; the single-theme rule wins over the host-theme guidance.

## Consequences

- Hosts that render MCP Apps show a player and review cards inline; others show links.
- Signed URLs expire, so the video card re-polls `get_video` for fresh ones.
- A view that needs another origin (for example a font host) needs a change to the declared CSP and this ADR.
- Directory review may ask for light-theme support; that would be a new ADR.
