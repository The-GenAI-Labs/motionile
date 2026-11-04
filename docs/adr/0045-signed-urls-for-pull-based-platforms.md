# 45. Signed URLs for pull-based platforms

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0028](0028-media-delivery-and-microphone-policy.md)

## Context

Instagram Reels, Threads and Facebook Reels do not accept an uploaded file in the publish call: Meta fetches the video itself from a URL the client supplies, and TikTok can do the same in its pull mode. The URL must be reachable by the platform's servers over public https. Motionile's media is private: only `media/` is served by the CDN and only through CloudFront signed cookies scoped to the owner or presigned URLs ([ADR 0028](0028-media-delivery-and-microphone-policy.md)). Making the object public, or handing out a long-lived address, would expose a user's video to anyone with the link.

## Decision

- For targets on Instagram, Threads, Facebook and TikTok the runner requests a short-lived signed URL from `MediaService.signed_url(key, ttl, owner_user_id=...)` and passes it to the provider as `MediaSource.signed_url`. The TTL is `PUBLISHING_PULL_URL_TTL_SECONDS` (default 3600, range 300 to 21600) and is also the `pull_url_ttl` of the `ProviderConfig`.
- The URL is created per attempt, right before the provider needs it, scoped to the owner, and never stored: it is not written to `publication_targets.state`, logs, audit metadata, events or responses. A retry or a resumed upload asks for a new one.
- Providers fail with `signed_url_required` when a pull platform receives no URL and never fall back to a public address.
- The URL must be public https, ASCII only and valid for the whole time the platform may take to fetch the file. Meta states at least two hours for Instagram, so the operator sets the TTL to 7200 for the Meta platforms. The CDN must answer a direct `200 video/mp4`, allow the platform fetchers (the Facebook `file_url` fetch is documented with the `facebookexternalhit` user agent) and `robots.txt` must not disallow the media path.
- TikTok keeps chunked `FILE_UPLOAD` because the engine always supplies a stream. Its pull mode is implemented for sources without a stream and would additionally need a verified domain; it is not used.

## Consequences

- Private media stays private; a leaked URL stops working after its TTL.
- A container whose processing outlives the TTL is replaced by the provider, which asks the engine for a new URL, rather than extending the address.
- Meta's fetcher behaviour (redirects, content type, user agent) is not fully documented, so the first live test per platform must confirm the CDN answers acceptably. It is listed as unverified in [`publishing.md`](../publishing.md).
