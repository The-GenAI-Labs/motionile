# 31. Predictable charging

- Status: Accepted
- Date: 2026-10-24
- Refines: [ADR 0018](0018-credit-lots-and-reservations.md)

## Context

A generation costs the platform a variable amount: model tokens, repairs, narration characters, render time. Charging the user that variable amount would make the price unknowable before they commit and would expose them to our model failures.

## Decision

- Credits are charged by a published formula whose parameters live in platform settings (`charging.*`):

  ```
  subtotal = base + per_second × seconds
  total    = ceil(subtotal × (100 + extra_aspect_percent × (aspects − 1)) / 100) + cloned_voice_premium
  ```

  `seconds` is the target duration for the estimate and the final video duration (rounded up to whole seconds) for the charge. The premium applies only when the selected voice is a cloned voice.

- `POST /v1/jobs/estimate` and `POST /v1/jobs` use the same function. The reservation equals the estimate. The charge is `min(formula(final duration), reservation)`, so it never exceeds what was reserved; the remainder is released.
- Failed and cancelled jobs release the whole reservation.
- True provider costs (tokens, characters, render time) are recorded in `usage_records` for margin analytics. They never change what the user pays.
- Revisions are new jobs with their own estimate and reservation ([ADR 0032](0032-revisions-as-child-jobs.md)).

## Consequences

- The user knows the price before submitting and never pays more than the estimate.
- Margin risk (a video that costs more than it charges) is ours and visible in the admin analytics (average cost versus credits charged), and is tuned by changing settings, not code.
- A final video shorter than the target costs less than the estimate.

## Amended 2026-11-02: web search premium and previews

- **Web search premium.** `charging.web_search_credits` is part of the formula when a search is priced. `on` and `auto` reserve it at creation (the `auto` reservation is the worst case, because whether a search happens is only known while the job runs); `off` reserves nothing. The premium is charged only when a search ran and produced at least one usable web source. That fact is read from the last `context.ready` event of the job, so a retry that ends in a failed or empty search overrides an earlier success, and a paid search whose retry finds no ready source is reported as `search_failed`. A provider answer with no result, or only filtered results, is `search_empty` and is not charged. The platform bears the provider spend of such a search; it is still recorded in `usage_records`.
- **Preview price.** A preview costs exactly `skills.preview_credits` and replaces the formula. A preview can only be created by `POST /v1/skills/{skillId}/try`: no public request schema has a `preview` field, so the fixed price cannot be used for a normal video. A preview uses a built-in voice (a cloned voice is refused, so the cloned voice premium is never waived), cannot be shared, and revising it gives a regular job at the regular price.
- **Jobs created before Phase 10** have no `web_search` option; they are unpriced for search and are not migrated.
- **Quotes are per request.** The estimate is not a binding token. `POST /v1/jobs` recomputes the price from the current settings and reserves that amount; the charge never exceeds the reservation.
