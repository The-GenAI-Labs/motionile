# 46. Dependency ordering for embeds, with a share-page fallback

- Status: Accepted
- Date: 2026-11-03

## Context

A blog article that explains a video is most useful when it embeds that video. The only way to embed is a public watch address, which exists only after another target (YouTube by default) has published. Publishing all targets at once would force the blog to guess or to skip the video. Conversely, a blog post must not be held hostage forever by a video target that fails, is not selected or ends up `unknown`.

## Decision

- A publication is a small graph. Each blog target (Blogger, Dev.to, Hashnode, WordPress, Ghost) that embeds the video (`embedVideo` is not `false`) depends on the first target of the embed platform (`embedPlatform`; the only embeddable platform today and the default is YouTube). `graph.dependencies_for` computes the dependencies when targets are created or edited and stores them in `publication_targets.depends_on`.
- A dependent target stays `pending` until every dependency is closed: `published`, `failed`, `cancelled`, or `unknown` with the automatic status checks exhausted. When a target settles, the `Concluder` dispatches its waiting dependents.
- If the dependency is `published` with a URL, the blog embeds that live URL.
- Otherwise (the dependency failed, was cancelled, stayed `unknown`, or no embed platform target exists) the runner creates or reuses the public share page of the job through the generation module's share service, with the owner's indexing choice (`shareAllowIndexing`), and embeds that address. The chosen embed and its source (`video` or `share`) are checkpointed in the target state.
- `canonicalUrl` is the explicit value or, with `canonicalToShare`, the share page.
- Targets without a dependency run in parallel, bounded by the platform rate limits.

## Consequences

- Blogs normally publish after the video, so a one-click publication to YouTube and a blog yields an article with a working embed.
- A failed video never blocks the article, but the article then links to the share page instead of embedding a player.
- Creating the share page is a side effect the user did not explicitly ask for; it follows the owner's indexing choice and is revocable through the share-link controls.
- Only one dependency level exists today. Another kind of dependency needs a change to `graph.py` and to this ADR.
