# 80. Curated runtime assets only

- Status: Accepted
- Date: 2026-11-12
- Refines: [ADR 0069](0069-runtime-1-1.md), [ADR 0064](0064-upload-scanning-order-clamav-and-sandboxed-parsing.md), [ADR 0076](0076-runtime-library-registry.md)

## Context

Lottie animations, 3D models and environment maps are data files, but they are not inert:

- Lottie files can carry After Effects expressions, JavaScript that the full lottie-web player runs through `eval` (`lottie_svg.js` reads `data.x` and evaluates it; verified 2026-11-08 in `phase13.5-library-research`). Text animators with `rn: 1` use `Math.random`, and image assets can point at external paths.
- glTF files can reference external buffers and images by `uri`, and extensions such as Draco, meshopt, KTX2 or BasisU need decoders that run in workers or WASM. GLTFLoader decodes embedded images through `blob:` URLs and `fetch` by default, both blocked in the render sandbox.
- Licences differ by source. Poly Haven (https://polyhaven.com/license) and Kenney (https://kenney.nl/support) publish CC0 assets, checked 2026-11-08. The LottieFiles "Lottie Simple License" (https://lottiefiles.com/page/license) has a share-alike condition and a clause against compiling files into a competing service, which needs legal review. The Noto Emoji Animation licence could not be confirmed on its official page.

Each format needs dedicated validation before a user-supplied file could be accepted.

## Decision

- **Curated only in this phase.** Scenes reach Lottie, glTF, texture and environment assets only from the curated table `runtime_assets` (module `modules/runtime_assets`, migration `0012`), referenced by slug (`ctx.lottie("icon-check")`, `three.gltf("device-phone")`, `three.texture("texture-grid")`, or component props such as `lottieIcon.asset` and `deviceMockup3D.model`). User-uploaded Lottie and 3D files wait for a later phase.
- **Licence records.** Each asset has `licence`, `licence_url`, `source_url`, `author`, `attribution_required`, tags, a description, its SHA-256 and an optional preview. An asset whose licence requires attribution can never be enabled, because renders carry no credit line for it. LottieFiles items are not included until the owner's legal review.
- **Admin curation.** `runtime.assets.manage` (granted to `admin`) uploads, edits, enables and disables assets at `/v1/admin/runtime-assets`. Uploads are read as bounded counted streams and scanned by `safety` first: images as `scene_image` (ClamAV, then child safety, then moderation), other files as `render_upload` (ClamAV). New assets start disabled.
- **Structural validation.** Lottie: parsed with size and depth limits; any expression (`x`), randomiser (`rn`), text layer, unsupported layer type or non-embedded image is refused. glTF: GLB only, with embedded buffers and PNG or JPEG images, no `uri` anywhere, extensions limited to an allowlist, and counts and triangles bounded. Textures and environment maps: PNG, JPEG or WebP at most 4,096 pixels per side, environment maps exactly 2:1. Every embedded image is screened as an image.
- **Starter set.** `apps/server/seeds/runtime_assets/` holds 17 CC0 assets: devices, shapes and Lottie icons authored in-house, and Poly Haven props and environment maps with each download URL and MD5 recorded. `python -m motionile.scripts.seed_runtime_assets` loads them.
- **Render path.** At render time the media pipeline stages the enabled slugs that a `runtime@1.2` composition names as quoted literals, through the `media.runtime_asset_sources` port that `runtime_assets` registers (so `media` never imports `runtime_assets`). The total is capped by `RENDER_MAX_RUNTIME_ASSET_BYTES` (16 MiB, `runtime_assets_too_large`), bytes are checked against the recorded size and SHA-256 (`runtime_asset_integrity`), and the payloads are injected as `window.__runtimeAssets`. Nothing is fetched: GLB images are decoded by the runtime with `createImageBitmap` from the injected bytes, and an unknown or disabled slug renders nothing and is reported as `asset_unknown`.
- **For the AI.** Scene generation receives the enabled catalog (slug, kind, tags, description, licence) as delimited data, and the static checks report a `ctx.lottie`, `three.gltf` or `three.texture` literal outside it as `asset_unknown`.

## Consequences

- Every asset in a video has a reviewed licence and passed the same scanning as other uploads.
- Users cannot bring their own animations or models yet. Accepting them needs an expression-free Lottie validator that holds against hostile files, GLB validation fuzzing, per-user storage and a decision on licence evidence.
- Seeded assets are reviewed in the pull request rather than scanned by ClamAV, because they are repository files with no uploader.
- Kenney assets were not used because its site blocks scripted downloads; the starter set has no third-party Lottie files.
