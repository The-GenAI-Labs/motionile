# Runtime components

Runtime components are reusable, brand-aware building blocks of `runtime@1.2` (Phase 13.5, ADR 0078). A `scene-module@2` declares the components it uses with typed props, and its builder mounts each one with `ctx.use("<id>")`:

```json
{
  "version": 2,
  "sceneId": "growth",
  "libraries": ["d3"],
  "components": [
    { "id": "chart", "name": "barChart", "props": { "bars": [{ "label": "Go", "value": 5400 }] } }
  ],
  "builder": "ctx.use(\"chart\");"
}
```

- **Catalog.** `apps/server/src/motionile/engine/render/runtime/v1_2/components/catalog.json` lists every component (name, group, script, schema, description, render-cost weight, libraries, asset props, composed props, examples); `schemas/<name>.json` holds its props schema (JSON Schema draft 2020-12, closed objects, every string, number and array bounded). The scene validator checks props against the schema (`component_props_invalid`), unknown names (`component_unknown`) and missing libraries (`library_undeclared`). The composer loads only the group scripts a composition needs.
- **Libraries.** A scene must declare every library its components need (column "Libraries" below); the component calls the matching `ctx` helper, never a library global.
- **Brand.** Colours and fonts come from the `--mo-*` tokens, which fall back from the brand palette (`--mo-brand-*`) to the unbranded theme. Canvas and WebGL components read the same tokens.
- **Aspect.** Every component lays itself out inside `ctx.safeArea`. Most take `region` (`full`, `top`, `bottom`, `left`, `right`); `left` and `right` stack into top and bottom halves in 9:16 and 1:1. Text shrinks to fit its box, never below the aspect's minimum font size (`--mo-text-small`), then spacing tightens.
- **Timing.** `at` and the other timing props take a word reference: `{ "word": 3 }` (index of a spoken word), `{ "text": "cache", "occurrence": 1 }` (a spoken word, matched without case and edge punctuation) or `{ "seconds": 1.2 }` (seconds into the scene). A word that is not spoken fails the build with a page error, like `ctx.at`.
- **Determinism.** Components animate only through the scene timeline and the time adapters; nothing reads the clock or `Math.random` (particles use `ctx.random`). Partial raster in headless Chromium can change anti-aliased pixels depending on the frame captured before, so components never run perpetual animations over static vector shapes, enter curved decorations with opacity instead of scale, round computed positions to whole pixels and draw animated strokes in their own composited layer.
- **Weight.** A scene's render-cost weight is the weight of its libraries plus the weight of its components; the job budget is `render.max_job_weight`.
- **Brand outro.** `Motionile.templates.endCard(ctx)` mounts the `endCard` component, so the composer loads `components/layout.js` whenever a job has a `brand-outro` scene.

Rendered examples: the golden compositions in `apps/server/tests/fixtures/compositions/v1_2/components/<group>/` contain every component. `tests/integration/engine/render/test_runtime_v1_2_components.py` renders them in all three aspects and writes one still per scene to `apps/server/test-results/render-components/<group>/<aspect>-<scene>.png` (for example `16x9-chart.png`); CI keeps them with the test results. Regenerate a golden after changing a component or the registry with `uv run python -c "from tests.component_goldens import write_component_goldens; write_component_goldens()"` from `apps/server`, and this page with `uv run python -c "from tests.component_docs import write_component_docs; write_component_docs()"` followed by Prettier.

## Text

### `highlightWords`

A sentence whose key words get a marker or underline when they are spoken.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/text/`, scene `marked`
- Rendered examples: `apps/server/test-results/render-components/text/16x9-marked.png`, `apps/server/test-results/render-components/text/9x16-marked.png`, `apps/server/test-results/render-components/text/1x1-marked.png`

| Prop         | Type                               | Required | Bounds              | Description                                                                    |
| ------------ | ---------------------------------- | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `text`       | string                             | yes      | 1 to 300 characters | The sentence                                                                   |
| `highlights` | list of object (`text`, `at`)      | yes      | 1 to 8 items        | Words or phrases to highlight                                                  |
| `style`      | one of `marker`, `underline`       | no       |                     | Highlight style (default marker)                                               |
| `size`       | one of `body`, `subtitle`, `title` | no       |                     | Type size (default subtitle)                                                   |
| `align`      | one of `center`, `start`           | no       |                     | Alignment (default center)                                                     |
| `at`         | word reference                     | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`     | region                             | no       |                     | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "text": "Caching keeps the hot data close to the processor",
  "highlights": [{ "text": "hot data" }, { "text": "processor" }]
}
```

### `kineticText`

Kinetic typography: the words of a line appear one by one as they are spoken.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/text/`, scene `kinetic`
- Rendered examples: `apps/server/test-results/render-components/text/16x9-kinetic.png`, `apps/server/test-results/render-components/text/9x16-kinetic.png`, `apps/server/test-results/render-components/text/1x1-kinetic.png`

| Prop       | Type                                          | Required | Bounds              | Description                                                                    |
| ---------- | --------------------------------------------- | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `text`     | string                                        | yes      | 1 to 200 characters | The line to show                                                               |
| `size`     | one of `body`, `subtitle`, `title`, `display` | no       |                     | Type size (default title)                                                      |
| `align`    | one of `center`, `start`                      | no       |                     | Alignment (default center)                                                     |
| `motion`   | one of `rise`, `pop`, `slide`, `fade`         | no       |                     | How each word enters (default rise)                                            |
| `sync`     | one of `spoken`, `stagger`                    | no       |                     | spoken matches words to the narration; stagger spaces them evenly              |
| `stagger`  | number                                        | no       | 0.02 to 1           | Seconds between words when a word is not spoken (default 0.14)                 |
| `emphasis` | list of string                                | no       | 1 to 8 items        | Words to emphasise                                                             |
| `at`       | word reference                                | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                                        | no       |                     | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "text": "Every great video begins with a question", "emphasis": ["question"] }
```

```json
{
  "text": "Fast. Simple. Clear.",
  "size": "display",
  "motion": "pop",
  "sync": "stagger",
  "stagger": 0.4
}
```

### `quote`

A quotation with an optional attribution, revealed word by word.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/text/`, scene `quoted`
- Rendered examples: `apps/server/test-results/render-components/text/16x9-quoted.png`, `apps/server/test-results/render-components/text/9x16-quoted.png`, `apps/server/test-results/render-components/text/1x1-quoted.png`

| Prop          | Type                       | Required | Bounds              | Description                                                                    |
| ------------- | -------------------------- | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `text`        | string                     | yes      | 1 to 280 characters | The quoted words, exactly as given in the input or a cited source              |
| `attribution` | string                     | no       | 1 to 80 characters  | Who said it                                                                    |
| `style`       | one of `card`, `plain`     | no       |                     | Card or plain layout (default card)                                            |
| `align`       | one of `start`, `center`   | no       |                     | Alignment (default start)                                                      |
| `sync`        | one of `spoken`, `stagger` | no       |                     | spoken matches words to the narration (default spoken)                         |
| `stagger`     | number                     | no       | 0.02 to 1           | Seconds between words that are not spoken (default 0.14)                       |
| `at`          | word reference             | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                     | no       |                     | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "text": "Simplicity is prerequisite for reliability.", "attribution": "Edsger W. Dijkstra" }
```

### `typewriter`

Text typed character by character with a blinking caret.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/text/`, scene `typed`
- Rendered examples: `apps/server/test-results/render-components/text/16x9-typed.png`, `apps/server/test-results/render-components/text/9x16-typed.png`, `apps/server/test-results/render-components/text/1x1-typed.png`

| Prop                  | Type                               | Required | Bounds              | Description                                                                    |
| --------------------- | ---------------------------------- | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `text`                | string                             | yes      | 1 to 300 characters | The text to type                                                               |
| `size`                | one of `body`, `subtitle`, `title` | no       |                     | Type size (default subtitle)                                                   |
| `align`               | one of `start`, `center`           | no       |                     | Alignment (default start)                                                      |
| `mono`                | boolean                            | no       |                     | Use the monospace font                                                         |
| `caret`               | boolean                            | no       |                     | Show the caret (default true)                                                  |
| `charactersPerSecond` | number                             | no       | 4 to 80             | Typing speed (default 24)                                                      |
| `at`                  | word reference                     | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`              | region                             | no       |                     | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "text": "npm install motionile", "mono": true, "at": { "seconds": 0.3 } }
```

## Layout

### `callout`

A marker on a point of the safe area with a connector and a label.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `pointer`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-pointer.png`, `apps/server/test-results/render-components/layout/9x16-pointer.png`, `apps/server/test-results/render-components/layout/1x1-pointer.png`

| Prop        | Type                                             | Required | Bounds              | Description                                                                    |
| ----------- | ------------------------------------------------ | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `text`      | string                                           | yes      | 1 to 120 characters | The label                                                                      |
| `target`    | point                                            | yes      |                     | The point to mark, as fractions of the safe area                               |
| `placement` | one of `auto`, `above`, `below`, `left`, `right` | no       |                     | Label side (default auto)                                                      |
| `marker`    | one of `ring`, `dot`                             | no       |                     | Marker style (default ring)                                                    |
| `at`        | word reference                                   | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |

```json
{ "text": "The cache sits here", "target": { "x": 0.3, "y": 0.6 } }
```

### `endCard`

The closing card: logo, call to action, handle, URL and credits from the brand profile.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `closing`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-closing.png`, `apps/server/test-results/render-components/layout/9x16-closing.png`, `apps/server/test-results/render-components/layout/1x1-closing.png`

| Prop          | Type    | Required | Bounds              | Description                                          |
| ------------- | ------- | -------- | ------------------- | ---------------------------------------------------- |
| `cta`         | string  | no       | 1 to 80 characters  | Call to action (default the brand end card's)        |
| `handle`      | string  | no       | 1 to 60 characters  | Social handle (default the brand's)                  |
| `url`         | string  | no       | 1 to 120 characters | Link shown without its scheme (default the brand's)  |
| `logo`        | boolean | no       |                     | Show the brand logo (default true)                   |
| `showCredits` | boolean | no       |                     | Show the brand credits (default the brand's setting) |

```json
{ "cta": "Follow for more explainers", "handle": "@motionile" }
```

### `grid`

A grid of two to nine cards with a title, an optional value and body.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `cards`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-cards.png`, `apps/server/test-results/render-components/layout/9x16-cards.png`, `apps/server/test-results/render-components/layout/1x1-cards.png`

| Prop      | Type                                            | Required | Bounds       | Description                                                                    |
| --------- | ----------------------------------------------- | -------- | ------------ | ------------------------------------------------------------------------------ |
| `items`   | list of object (`title`, `body`, `value`, `at`) | yes      | 2 to 9 items | The cards                                                                      |
| `columns` | integer                                         | no       | 1 to 4       | Columns in landscape; portrait and square use at most 2 and 3                  |
| `stagger` | number                                          | no       | 0.05 to 1    | Seconds between cards (default 0.15)                                           |
| `at`      | word reference                                  | no       |              | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`  | region                                          | no       |              | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "items": [
    { "title": "Fast", "body": "Answers in milliseconds" },
    { "title": "Cheap", "body": "Runs on one machine" },
    { "title": "Simple", "body": "One file to configure" }
  ]
}
```

### `lowerThird`

A name and role panel at the bottom of the safe area.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `lower`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-lower.png`, `apps/server/test-results/render-components/layout/9x16-lower.png`, `apps/server/test-results/render-components/layout/1x1-lower.png`

| Prop       | Type                   | Required | Bounds             | Description                                                                    |
| ---------- | ---------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `title`    | string                 | yes      | 1 to 60 characters | The main line, such as a name or topic                                         |
| `subtitle` | string                 | no       | 1 to 80 characters | The second line                                                                |
| `side`     | one of `left`, `right` | no       |                    | Which side (default left)                                                      |
| `at`       | word reference         | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `until`    | word reference         | no       |                    | When the panel leaves (default it stays)                                       |

```json
{ "title": "Step one", "subtitle": "Resolve the name", "at": { "seconds": 0.5 } }
```

### `splitScreen`

Two panels side by side, stacked in portrait and square, for comparisons.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `split`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-split.png`, `apps/server/test-results/render-components/layout/9x16-split.png`, `apps/server/test-results/render-components/layout/1x1-split.png`

| Prop       | Type                            | Required | Bounds | Description                                                                    |
| ---------- | ------------------------------- | -------- | ------ | ------------------------------------------------------------------------------ |
| `first`    | panel                           | yes      |        | The first panel (left, or top when stacked)                                    |
| `second`   | panel                           | yes      |        | The second panel (right, or bottom when stacked)                               |
| `divider`  | one of `line`, `versus`, `none` | no       |        | What sits between the panels (default line)                                    |
| `at`       | word reference                  | no       |        | When the component starts: a spoken word or seconds into the scene (default 0) |
| `secondAt` | word reference                  | no       |        | When the second panel enters                                                   |

```json
{
  "first": { "heading": "Polling", "body": "Ask again and again", "tone": "negative" },
  "second": { "heading": "Webhooks", "body": "Get told once", "tone": "positive" },
  "divider": "versus"
}
```

### `titleCard`

A title with an optional eyebrow and subtitle and an accent rule.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/layout/`, scene `title`
- Rendered examples: `apps/server/test-results/render-components/layout/16x9-title.png`, `apps/server/test-results/render-components/layout/9x16-title.png`, `apps/server/test-results/render-components/layout/1x1-title.png`

| Prop         | Type                           | Required | Bounds              | Description                                                                    |
| ------------ | ------------------------------ | -------- | ------------------- | ------------------------------------------------------------------------------ |
| `title`      | string                         | yes      | 1 to 90 characters  | The title                                                                      |
| `subtitle`   | string                         | no       | 1 to 160 characters | A line under the title                                                         |
| `eyebrow`    | string                         | no       | 1 to 40 characters  | A small label above the title                                                  |
| `align`      | one of `center`, `start`       | no       |                     | Alignment (default center)                                                     |
| `size`       | one of `title`, `display`      | no       |                     | Title size (default display when the card fills the safe area)                 |
| `motion`     | one of `rise`, `fade`, `scale` | no       |                     | Entrance (default rise)                                                        |
| `at`         | word reference                 | no       |                     | When the component starts: a spoken word or seconds into the scene (default 0) |
| `subtitleAt` | word reference                 | no       |                     | When the subtitle enters                                                       |
| `region`     | region                         | no       |                     | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "title": "How DNS works",
  "eyebrow": "Networking basics",
  "subtitle": "From a name to an address"
}
```

```json
{ "title": "Chapter two", "align": "start", "motion": "fade", "region": "top" }
```

## Data

### `barChart`

An animated bar chart laid out with d3 scales; bars grow one by one.

- Libraries: `d3`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `bars`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-bars.png`, `apps/server/test-results/render-components/data/9x16-bars.png`, `apps/server/test-results/render-components/data/1x1-bars.png`

| Prop          | Type                                                 | Required | Bounds                 | Description                                                                    |
| ------------- | ---------------------------------------------------- | -------- | ---------------------- | ------------------------------------------------------------------------------ |
| `bars`        | list of object (`label`, `value`, `highlight`, `at`) | yes      | 1 to 12 items          | The bars                                                                       |
| `orientation` | one of `auto`, `vertical`, `horizontal`              | no       |                        | auto is vertical in landscape and horizontal in portrait                       |
| `title`       | string                                               | no       | 1 to 80 characters     | Chart title                                                                    |
| `max`         | number                                               | no       | 1e-06 to 1000000000000 | Top of the value axis (default the largest value)                              |
| `format`      | number format                                        | no       |                        | How values are written                                                         |
| `stagger`     | number                                               | no       | 0 to 1                 | Seconds between bars (default 0.12)                                            |
| `at`          | word reference                                       | no       |                        | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                                               | no       |                        | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "title": "Requests per second",
  "bars": [
    { "label": "Python", "value": 1200 },
    { "label": "Go", "value": 5400, "highlight": true },
    { "label": "Rust", "value": 6100 }
  ],
  "format": { "compact": true }
}
```

### `counter`

A number that counts from one value to another, with a label.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `count`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-count.png`, `apps/server/test-results/render-components/data/9x16-count.png`, `apps/server/test-results/render-components/data/1x1-count.png`

| Prop       | Type                                  | Required | Bounds                                | Description                                                                    |
| ---------- | ------------------------------------- | -------- | ------------------------------------- | ------------------------------------------------------------------------------ |
| `to`       | number                                | yes      | -1000000000000000 to 1000000000000000 | Final value                                                                    |
| `from`     | number                                | no       | -1000000000000000 to 1000000000000000 | Starting value (default 0)                                                     |
| `duration` | number                                | no       | 0.2 to 10                             | Seconds to count (default 1.5)                                                 |
| `label`    | string                                | no       | 1 to 80 characters                    | Text under the number                                                          |
| `format`   | number format                         | no       |                                       | How the number is written                                                      |
| `size`     | one of `subtitle`, `title`, `display` | no       |                                       | Number size (default display)                                                  |
| `align`    | one of `center`, `start`              | no       |                                       | Alignment (default center)                                                     |
| `at`       | word reference                        | no       |                                       | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                                | no       |                                       | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "to": 1000000, "label": "requests every day", "format": { "compact": true, "suffix": "+" } }
```

### `donutChart`

Shares of a whole as a donut laid out with d3 pie, with a legend and a centre value.

- Libraries: `d3`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `donut`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-donut.png`, `apps/server/test-results/render-components/data/9x16-donut.png`, `apps/server/test-results/render-components/data/1x1-donut.png`

| Prop          | Type                                           | Required | Bounds             | Description                                                                    |
| ------------- | ---------------------------------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `segments`    | list of object (`label`, `value`, `highlight`) | yes      | 1 to 8 items       | The segments                                                                   |
| `centerValue` | string                                         | no       | 1 to 12 characters | Large text in the middle                                                       |
| `centerLabel` | string                                         | no       | 1 to 24 characters | Small text under the centre value                                              |
| `showPercent` | boolean                                        | no       |                    | Show percentages in the legend (default true)                                  |
| `title`       | string                                         | no       | 1 to 80 characters | Chart title                                                                    |
| `format`      | number format                                  | no       |                    | How values are written when percentages are off                                |
| `at`          | word reference                                 | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                                         | no       |                    | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "segments": [
    { "label": "Compute", "value": 55, "highlight": true },
    { "label": "Storage", "value": 30 },
    { "label": "Network", "value": 15 }
  ],
  "centerValue": "55%",
  "centerLabel": "compute"
}
```

### `lineChart`

One to four series drawn as lines with d3 scales and shapes, with end labels.

- Libraries: `d3`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `lines`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-lines.png`, `apps/server/test-results/render-components/data/9x16-lines.png`, `apps/server/test-results/render-components/data/1x1-lines.png`

| Prop       | Type                                           | Required | Bounds                          | Description                                                                    |
| ---------- | ---------------------------------------------- | -------- | ------------------------------- | ------------------------------------------------------------------------------ |
| `series`   | list of object (`name`, `points`, `highlight`) | yes      | 1 to 4 items                    | The series                                                                     |
| `labels`   | list of string                                 | no       | 2 to 60 items                   | Labels along the horizontal axis                                               |
| `title`    | string                                         | no       | 1 to 80 characters              | Chart title                                                                    |
| `min`      | number                                         | no       | -1000000000000 to 1000000000000 | Bottom of the value axis                                                       |
| `max`      | number                                         | no       | -1000000000000 to 1000000000000 | Top of the value axis                                                          |
| `format`   | number format                                  | no       |                                 | How values are written                                                         |
| `duration` | number                                         | no       | 0.3 to 8                        | Seconds to draw the lines (default 1.6)                                        |
| `at`       | word reference                                 | no       |                                 | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                                         | no       |                                 | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "title": "Monthly users",
  "series": [{ "name": "Users", "points": [120, 180, 260, 410, 600, 880], "highlight": true }],
  "labels": ["Jan", "Feb", "Mar", "Apr", "May", "Jun"],
  "format": { "compact": true }
}
```

### `table`

A table of up to five columns and eight rows, revealed row by row.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `plans`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-plans.png`, `apps/server/test-results/render-components/data/9x16-plans.png`, `apps/server/test-results/render-components/data/1x1-plans.png`

| Prop           | Type                              | Required | Bounds             | Description                                                                    |
| -------------- | --------------------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `columns`      | list of object (`label`, `align`) | yes      | 1 to 5 items       | The columns                                                                    |
| `rows`         | list of list of string            | yes      | 1 to 8 items       | The rows                                                                       |
| `highlightRow` | integer                           | no       | 0 to 7             | Index of a row to highlight                                                    |
| `highlightAt`  | word reference                    | no       |                    | When the highlight appears                                                     |
| `title`        | string                            | no       | 1 to 80 characters | Table title                                                                    |
| `stagger`      | number                            | no       | 0 to 1             | Seconds between rows (default 0.12)                                            |
| `at`           | word reference                    | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`       | region                            | no       |                    | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "columns": [{ "label": "Plan" }, { "label": "Price", "align": "end" }],
  "rows": [
    ["Free", "0"],
    ["Pro", "499"]
  ],
  "highlightRow": 1
}
```

### `timeline`

Two to six events on a line that draws itself, horizontal in landscape and vertical in portrait.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/data/`, scene `history`
- Rendered examples: `apps/server/test-results/render-components/data/16x9-history.png`, `apps/server/test-results/render-components/data/9x16-history.png`, `apps/server/test-results/render-components/data/1x1-history.png`

| Prop          | Type                                            | Required | Bounds       | Description                                                                    |
| ------------- | ----------------------------------------------- | -------- | ------------ | ------------------------------------------------------------------------------ |
| `events`      | list of object (`label`, `title`, `body`, `at`) | yes      | 2 to 6 items | The events                                                                     |
| `orientation` | one of `auto`, `horizontal`, `vertical`         | no       |              | auto follows the aspect                                                        |
| `stagger`     | number                                          | no       | 0.05 to 2    | Seconds between events (default 0.4)                                           |
| `at`          | word reference                                  | no       |              | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                                          | no       |              | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "events": [
    { "label": "1969", "title": "ARPANET" },
    { "label": "1983", "title": "TCP/IP" },
    { "label": "1991", "title": "The web" }
  ]
}
```

## Tech

### `architectureDiagram`

A layered architecture: layers stack top to bottom, nodes spread across each layer, connections draw between them.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/tech/`, scene `arch`
- Rendered examples: `apps/server/test-results/render-components/tech/16x9-arch.png`, `apps/server/test-results/render-components/tech/9x16-arch.png`, `apps/server/test-results/render-components/tech/1x1-arch.png`

| Prop          | Type                              | Required | Bounds        | Description                                                                    |
| ------------- | --------------------------------- | -------- | ------------- | ------------------------------------------------------------------------------ |
| `layers`      | list of object (`label`, `nodes`) | yes      | 2 to 5 items  | The layers from top to bottom                                                  |
| `connections` | list of object (`from`, `to`)     | no       | 0 to 16 items | Connections between nodes                                                      |
| `stagger`     | number                            | no       | 0.05 to 2     | Seconds between layers (default 0.5)                                           |
| `at`          | word reference                    | no       |               | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                            | no       |               | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "layers": [
    {
      "label": "Clients",
      "nodes": [
        { "id": "web", "label": "Web" },
        { "id": "app", "label": "App" }
      ]
    },
    { "label": "Services", "nodes": [{ "id": "api", "label": "API" }] },
    {
      "label": "Data",
      "nodes": [
        { "id": "db", "label": "Postgres" },
        { "id": "cache", "label": "Redis" }
      ]
    }
  ],
  "connections": [
    { "from": "web", "to": "api" },
    { "from": "app", "to": "api" },
    { "from": "api", "to": "db" },
    { "from": "api", "to": "cache" }
  ]
}
```

### `codeBlock`

Code highlighted on the server, revealed line by line, with focused lines.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Composer props: `highlighted`
- Golden: `tests/fixtures/compositions/v1_2/components/tech/`, scene `code`
- Rendered examples: `apps/server/test-results/render-components/tech/16x9-code.png`, `apps/server/test-results/render-components/tech/9x16-code.png`, `apps/server/test-results/render-components/tech/1x1-code.png`

| Prop          | Type                                                                                                                                                                                                                            | Required | Bounds                | Description                                                                              |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- | --------------------- | ---------------------------------------------------------------------------------------- |
| `code`        | string                                                                                                                                                                                                                          | yes      | 1 to 4000 characters  | The code                                                                                 |
| `language`    | one of `bash`, `c`, `cpp`, `csharp`, `css`, `go`, `html`, `java`, `javascript`, `js`, `json`, `jsx`, `kotlin`, `php`, `py`, `python`, `ruby`, `rust`, `shell`, `sql`, `swift`, `text`, `ts`, `tsx`, `typescript`, `yaml`, `yml` | yes      |                       | Language used for highlighting                                                           |
| `title`       | string                                                                                                                                                                                                                          | no       | 1 to 40 characters    | File name in the title bar                                                               |
| `focusLines`  | list of integer                                                                                                                                                                                                                 | no       | 1 to 40 items; unique | Lines to focus                                                                           |
| `focusAt`     | word reference                                                                                                                                                                                                                  | no       |                       | When the focus appears                                                                   |
| `lineNumbers` | boolean                                                                                                                                                                                                                         | no       |                       | Show line numbers (default true)                                                         |
| `reveal`      | one of `lines`, `none`                                                                                                                                                                                                          | no       |                       | Reveal the lines one by one or show them at once (default lines)                         |
| `at`          | word reference                                                                                                                                                                                                                  | no       |                       | When the component starts: a spoken word or seconds into the scene (default 0)           |
| `region`      | region                                                                                                                                                                                                                          | no       |                       | Part of the safe area to fill; left and right stack in portrait and square               |
| `highlighted` | list of list of object (`t`, `c`)                                                                                                                                                                                               | no       | 0 to 200 items        | Written by the composer. Written by the composer from code and language; never supply it |

```json
{
  "code": "def greet(name):\n    return f\"Hello, {name}\"",
  "language": "python",
  "title": "greet.py",
  "focusLines": [2]
}
```

### `flowDiagram`

A flow chart laid out in ranks automatically; nodes appear and edges draw in order.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/tech/`, scene `flow`
- Rendered examples: `apps/server/test-results/render-components/tech/16x9-flow.png`, `apps/server/test-results/render-components/tech/9x16-flow.png`, `apps/server/test-results/render-components/tech/1x1-flow.png`

| Prop        | Type                                         | Required | Bounds        | Description                                                                    |
| ----------- | -------------------------------------------- | -------- | ------------- | ------------------------------------------------------------------------------ |
| `nodes`     | list of object (`id`, `label`, `kind`, `at`) | yes      | 2 to 8 items  | The nodes                                                                      |
| `edges`     | list of object (`from`, `to`, `label`)       | no       | 0 to 12 items | The edges                                                                      |
| `direction` | one of `auto`, `horizontal`, `vertical`      | no       |               | auto is horizontal in landscape                                                |
| `stagger`   | number                                       | no       | 0.05 to 2     | Seconds between ranks (default 0.5)                                            |
| `at`        | word reference                               | no       |               | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`    | region                                       | no       |               | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "nodes": [
    { "id": "request", "label": "Request", "kind": "terminal" },
    { "id": "cache", "label": "In cache?", "kind": "decision" },
    { "id": "db", "label": "Query database" },
    { "id": "reply", "label": "Reply", "kind": "terminal" }
  ],
  "edges": [
    { "from": "request", "to": "cache" },
    { "from": "cache", "to": "db", "label": "no" },
    { "from": "cache", "to": "reply", "label": "yes" },
    { "from": "db", "to": "reply" }
  ]
}
```

### `sequenceDiagram`

A sequence diagram: actors with lifelines and messages that draw one after another.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/tech/`, scene `seq`
- Rendered examples: `apps/server/test-results/render-components/tech/16x9-seq.png`, `apps/server/test-results/render-components/tech/9x16-seq.png`, `apps/server/test-results/render-components/tech/1x1-seq.png`

| Prop       | Type                                                 | Required | Bounds        | Description                                                                    |
| ---------- | ---------------------------------------------------- | -------- | ------------- | ------------------------------------------------------------------------------ |
| `actors`   | list of object (`id`, `label`)                       | yes      | 2 to 5 items  | The actors from left to right                                                  |
| `messages` | list of object (`from`, `to`, `label`, `kind`, `at`) | yes      | 1 to 10 items | The messages in order                                                          |
| `stagger`  | number                                               | no       | 0.05 to 2     | Seconds between messages (default 0.6)                                         |
| `at`       | word reference                                       | no       |               | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                                               | no       |               | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "actors": [
    { "id": "browser", "label": "Browser" },
    { "id": "server", "label": "Server" }
  ],
  "messages": [
    { "from": "browser", "to": "server", "label": "GET /" },
    { "from": "server", "to": "browser", "label": "200 OK", "kind": "reply" }
  ]
}
```

### `terminal`

A terminal window where commands are typed and their output appears.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/tech/`, scene `shell`
- Rendered examples: `apps/server/test-results/render-components/tech/16x9-shell.png`, `apps/server/test-results/render-components/tech/9x16-shell.png`, `apps/server/test-results/render-components/tech/1x1-shell.png`

| Prop                  | Type                                  | Required | Bounds             | Description                                                                    |
| --------------------- | ------------------------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `lines`               | list of object (`kind`, `text`, `at`) | yes      | 1 to 14 items      | The lines in order                                                             |
| `prompt`              | string                                | no       | 1 to 12 characters | Prompt before commands (default $)                                             |
| `title`               | string                                | no       | 1 to 40 characters | Window title                                                                   |
| `charactersPerSecond` | number                                | no       | 5 to 80            | Typing speed (default 30)                                                      |
| `pause`               | number                                | no       | 0 to 3             | Seconds after each line (default 0.3)                                          |
| `at`                  | word reference                        | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`              | region                                | no       |                    | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "lines": [
    { "kind": "command", "text": "git status" },
    { "kind": "output", "text": "nothing to commit, working tree clean" }
  ],
  "title": "zsh"
}
```

## Math

### `equation`

One to six lines of TeX rendered with KaTeX and revealed in turn, each with an optional note.

- Libraries: `katex`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/math/`, scene `euler`
- Rendered examples: `apps/server/test-results/render-components/math/16x9-euler.png`, `apps/server/test-results/render-components/math/9x16-euler.png`, `apps/server/test-results/render-components/math/1x1-euler.png`

| Prop      | Type                                  | Required | Bounds       | Description                                                                    |
| --------- | ------------------------------------- | -------- | ------------ | ------------------------------------------------------------------------------ |
| `lines`   | list of object (`tex`, `note`, `at`)  | yes      | 1 to 6 items | The lines                                                                      |
| `size`    | one of `subtitle`, `title`, `display` | no       |              | Type size (default title)                                                      |
| `align`   | one of `center`, `start`              | no       |              | Alignment (default center)                                                     |
| `stagger` | number                                | no       | 0.05 to 3    | Seconds between lines (default 0.8)                                            |
| `at`      | word reference                        | no       |              | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`  | region                                | no       |              | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "lines": [{ "tex": "e^{i\\pi} + 1 = 0", "note": "Euler's identity" }] }
```

### `graphPlot`

Function curves on axes drawn with d3, with optional marked points.

- Libraries: `d3`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/math/`, scene `plot`
- Rendered examples: `apps/server/test-results/render-components/math/16x9-plot.png`, `apps/server/test-results/render-components/math/9x16-plot.png`, `apps/server/test-results/render-components/math/1x1-plot.png`

| Prop       | Type                                                                              | Required | Bounds             | Description                                                                    |
| ---------- | --------------------------------------------------------------------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `curves`   | list of object (`kind`, `coefficients`, `a`, `b`, `c`, `d`, `label`, `highlight`) | yes      | 1 to 3 items       | The curves                                                                     |
| `x`        | range                                                                             | no       |                    | Horizontal range (default -5 to 5)                                             |
| `y`        | range                                                                             | no       |                    | Vertical range (default from the curves)                                       |
| `points`   | list of object (`x`, `y`, `label`)                                                | no       | 1 to 8 items       | Points to mark                                                                 |
| `grid`     | boolean                                                                           | no       |                    | Draw grid lines (default true)                                                 |
| `title`    | string                                                                            | no       | 1 to 80 characters | Plot title                                                                     |
| `duration` | number                                                                            | no       | 0.3 to 8           | Seconds to draw each curve (default 1.4)                                       |
| `at`       | word reference                                                                    | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                                                                            | no       |                    | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "curves": [{ "kind": "polynomial", "coefficients": [0, 0, 1], "label": "x²", "highlight": true }],
  "x": { "min": -3, "max": 3 },
  "points": [{ "x": 2, "y": 4, "label": "(2, 4)" }]
}
```

## Media

### `imageFrame`

A scene image in a frame with a slow pan or zoom and an optional caption.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/media/`, scene `lake`
- Rendered examples: `apps/server/test-results/render-components/media/16x9-lake.png`, `apps/server/test-results/render-components/media/9x16-lake.png`, `apps/server/test-results/render-components/media/1x1-lake.png`

| Prop      | Type                                                                  | Required | Bounds                                                                                | Description                                                                    |
| --------- | --------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `image`   | string                                                                | yes      | 36 to 36 characters; `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` | ID of an image in the scene's available media                                  |
| `fit`     | one of `cover`, `contain`                                             | no       |                                                                                       | How the image fills the frame (default cover)                                  |
| `motion`  | one of `kenBurns`, `zoomIn`, `zoomOut`, `panLeft`, `panRight`, `none` | no       |                                                                                       | Camera motion (default kenBurns)                                               |
| `focus`   | point                                                                 | no       |                                                                                       | Point the zoom moves towards                                                   |
| `caption` | string                                                                | no       | 1 to 120 characters                                                                   | Caption under the image                                                        |
| `frame`   | one of `rounded`, `none`                                              | no       |                                                                                       | Rounded corners and border, or none (default rounded)                          |
| `at`      | word reference                                                        | no       |                                                                                       | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`  | region                                                                | no       |                                                                                       | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "image": "0199eb00-0000-7000-8000-0000000000b1", "caption": "A calm lake", "motion": "zoomIn" }
```

### `lottieIcon`

A curated Lottie icon or illustration from the runtime asset library, with an optional label.

- Libraries: `lottie`
- Render-cost weight: 1
- Curated asset props: `asset`
- Golden: `tests/fixtures/compositions/v1_2/components/media/`, scene `done`
- Rendered examples: `apps/server/test-results/render-components/media/16x9-done.png`, `apps/server/test-results/render-components/media/9x16-done.png`, `apps/server/test-results/render-components/media/1x1-done.png`

| Prop     | Type                              | Required | Bounds                                  | Description                                                                    |
| -------- | --------------------------------- | -------- | --------------------------------------- | ------------------------------------------------------------------------------ |
| `asset`  | string                            | yes      | 1 to 64 characters; `^[a-z0-9-]{1,64}$` | Slug of a curated Lottie asset                                                 |
| `size`   | one of `small`, `medium`, `large` | no       |                                         | Icon size (default medium)                                                     |
| `loop`   | boolean                           | no       |                                         | Loop the animation                                                             |
| `speed`  | number                            | no       | 0.1 to 10                               | Playback speed (default 1)                                                     |
| `label`  | string                            | no       | 1 to 60 characters                      | Text under the icon                                                            |
| `align`  | one of `center`, `start`, `end`   | no       |                                         | Horizontal position (default center)                                           |
| `at`     | word reference                    | no       |                                         | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region` | region                            | no       |                                         | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "asset": "icon-check", "label": "Done", "size": "large" }
```

### `sequencePlayer`

A scene image sequence played frame by frame in a frame, with an optional caption.

- Libraries: none (GSAP only)
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/media/`, scene `waves`
- Rendered examples: `apps/server/test-results/render-components/media/16x9-waves.png`, `apps/server/test-results/render-components/media/9x16-waves.png`, `apps/server/test-results/render-components/media/1x1-waves.png`

| Prop       | Type                      | Required | Bounds                                                                                | Description                                                                    |
| ---------- | ------------------------- | -------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `sequence` | string                    | yes      | 36 to 36 characters; `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` | ID of a sequence in the scene's available media                                |
| `start`    | number                    | no       | 0 to 120                                                                              | Seconds into the scene when playback starts (default 0)                        |
| `loop`     | boolean                   | no       |                                                                                       | Loop the sequence                                                              |
| `fit`      | one of `cover`, `contain` | no       |                                                                                       | How the frames fill the frame (default cover)                                  |
| `caption`  | string                    | no       | 1 to 120 characters                                                                   | Caption under the frames                                                       |
| `frame`    | one of `rounded`, `none`  | no       |                                                                                       | Rounded corners and border, or none (default rounded)                          |
| `at`       | word reference            | no       |                                                                                       | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`   | region                    | no       |                                                                                       | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "sequence": "0199eb00-0000-7000-8000-0000000000b2", "loop": true }
```

## 3D

### `deviceMockup3D`

A 3D phone or laptop with a scene screenshot on its screen, turning slowly.

- Libraries: `three`
- Render-cost weight: 3
- Curated asset props: `model`, `environment`
- Golden: `tests/fixtures/compositions/v1_2/components/three-d/`, scene `phone`
- Rendered examples: `apps/server/test-results/render-components/three-d/16x9-phone.png`, `apps/server/test-results/render-components/three-d/9x16-phone.png`, `apps/server/test-results/render-components/three-d/1x1-phone.png`

| Prop          | Type                            | Required | Bounds                                                                                | Description                                                                    |
| ------------- | ------------------------------- | -------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `device`      | one of `phone`, `laptop`        | no       |                                                                                       | Which device (default phone)                                                   |
| `model`       | string                          | no       | 1 to 64 characters; `^[a-z0-9-]{1,64}$`                                               | Slug of a curated device model; a built-in model is used without it            |
| `environment` | string                          | no       | 1 to 64 characters; `^[a-z0-9-]{1,64}$`                                               | Slug of a curated environment map for reflections                              |
| `screen`      | string                          | no       | 36 to 36 characters; `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` | ID of a scene image shown on the screen                                        |
| `motion`      | one of `turn`, `float`, `orbit` | no       |                                                                                       | Continuous motion (default turn)                                               |
| `angle`       | number                          | no       | -60 to 60                                                                             | Starting yaw in degrees (default -20)                                          |
| `at`          | word reference                  | no       |                                                                                       | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                          | no       |                                                                                       | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "device": "phone", "model": "device-phone" }
```

```json
{ "device": "laptop", "motion": "float" }
```

### `globe3D`

A rotating 3D globe with markers at latitudes and longitudes and arcs between them.

- Libraries: `three`
- Render-cost weight: 2
- Curated asset props: `texture`
- Golden: `tests/fixtures/compositions/v1_2/components/three-d/`, scene `globe`
- Rendered examples: `apps/server/test-results/render-components/three-d/16x9-globe.png`, `apps/server/test-results/render-components/three-d/9x16-globe.png`, `apps/server/test-results/render-components/three-d/1x1-globe.png`

| Prop      | Type                                   | Required | Bounds                                  | Description                                                                    |
| --------- | -------------------------------------- | -------- | --------------------------------------- | ------------------------------------------------------------------------------ |
| `markers` | list of object (`lat`, `lon`, `label`) | no       | 1 to 8 items                            | The markers                                                                    |
| `arcs`    | list of object (`from`, `to`)          | no       | 1 to 6 items                            | Arcs between markers                                                           |
| `turns`   | number                                 | no       | 0 to 4                                  | Rotations over the scene (default 0.25)                                        |
| `style`   | one of `dots`, `wire`, `solid`         | no       |                                         | Surface style (default dots)                                                   |
| `texture` | string                                 | no       | 1 to 64 characters; `^[a-z0-9-]{1,64}$` | Slug of a curated equirectangular texture for the solid style                  |
| `at`      | word reference                         | no       |                                         | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`  | region                                 | no       |                                         | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "markers": [
    { "lat": 19.08, "lon": 72.88, "label": "Mumbai" },
    { "lat": 51.51, "lon": -0.13, "label": "London" }
  ],
  "arcs": [{ "from": 0, "to": 1 }]
}
```

### `isometricStack`

Labelled layers that drop into an isometric 3D stack one by one.

- Libraries: `three`
- Render-cost weight: 2
- Golden: `tests/fixtures/compositions/v1_2/components/three-d/`, scene `stack`
- Rendered examples: `apps/server/test-results/render-components/three-d/16x9-stack.png`, `apps/server/test-results/render-components/three-d/9x16-stack.png`, `apps/server/test-results/render-components/three-d/1x1-stack.png`

| Prop      | Type                                     | Required | Bounds       | Description                                                                    |
| --------- | ---------------------------------------- | -------- | ------------ | ------------------------------------------------------------------------------ |
| `layers`  | list of object (`label`, `detail`, `at`) | yes      | 2 to 6 items | The layers from bottom to top                                                  |
| `spin`    | boolean                                  | no       |              | Turn the stack slowly (default true)                                           |
| `stagger` | number                                   | no       | 0.05 to 2    | Seconds between layers (default 0.5)                                           |
| `at`      | word reference                           | no       |              | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`  | region                                   | no       |              | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "layers": [
    { "label": "Hardware" },
    { "label": "Operating system" },
    { "label": "Runtime" },
    { "label": "Your app", "detail": "What users see" }
  ]
}
```

### `particles3D`

A field of seeded 3D particles in a shape, drifting or swirling as a pure function of time.

- Libraries: `three`
- Render-cost weight: 3
- Golden: `tests/fixtures/compositions/v1_2/components/three-d/`, scene `stars`
- Rendered examples: `apps/server/test-results/render-components/three-d/16x9-stars.png`, `apps/server/test-results/render-components/three-d/9x16-stars.png`, `apps/server/test-results/render-components/three-d/1x1-stars.png`

| Prop     | Type                                      | Required | Bounds       | Description                                                                    |
| -------- | ----------------------------------------- | -------- | ------------ | ------------------------------------------------------------------------------ |
| `count`  | integer                                   | no       | 100 to 5000  | Number of particles (default 1500)                                             |
| `shape`  | one of `sphere`, `cube`, `galaxy`, `wave` | no       |              | Arrangement (default sphere)                                                   |
| `motion` | one of `drift`, `swirl`, `pulse`          | no       |              | Motion (default swirl)                                                         |
| `color`  | one of `accent`, `secondary`, `text`      | no       |              | Particle colour token (default accent)                                         |
| `size`   | number                                    | no       | 1 to 12      | Particle size in pixels (default 4)                                            |
| `seed`   | integer                                   | no       | 0 to 1000000 | Seed for the positions                                                         |
| `at`     | word reference                            | no       |              | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region` | region                                    | no       |              | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "shape": "galaxy", "count": 2500 }
```

```json
{ "shape": "wave", "motion": "pulse", "color": "secondary" }
```

### `text3D`

A short word or number extruded in 3D in the heading font, swinging or spinning.

- Libraries: `three`
- Render-cost weight: 2
- Golden: `tests/fixtures/compositions/v1_2/components/three-d/`, scene `word`
- Rendered examples: `apps/server/test-results/render-components/three-d/16x9-word.png`, `apps/server/test-results/render-components/three-d/9x16-word.png`, `apps/server/test-results/render-components/three-d/1x1-word.png`

| Prop     | Type                                    | Required | Bounds             | Description                                                                    |
| -------- | --------------------------------------- | -------- | ------------------ | ------------------------------------------------------------------------------ |
| `text`   | string                                  | yes      | 1 to 24 characters | The text                                                                       |
| `depth`  | number                                  | no       | 0.05 to 1          | Extrusion depth relative to the letter height (default 0.3)                    |
| `motion` | one of `swing`, `spin`, `tilt`, `float` | no       |                    | Continuous motion (default swing)                                              |
| `at`     | word reference                          | no       |                    | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region` | region                                  | no       |                    | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{ "text": "404" }
```

```json
{ "text": "API", "motion": "spin", "depth": 0.5 }
```

## Style

### `sketchify`

Hand-drawn shapes, arrows and labels drawn on with Rough.js and a fixed seed.

- Libraries: `rough`
- Render-cost weight: 1
- Golden: `tests/fixtures/compositions/v1_2/components/style/`, scene `sketch`
- Rendered examples: `apps/server/test-results/render-components/style/16x9-sketch.png`, `apps/server/test-results/render-components/style/9x16-sketch.png`, `apps/server/test-results/render-components/style/1x1-sketch.png`

| Prop          | Type                                                                                          | Required | Bounds        | Description                                                                    |
| ------------- | --------------------------------------------------------------------------------------------- | -------- | ------------- | ------------------------------------------------------------------------------ |
| `shapes`      | list of object (`kind`, `x`, `y`, `width`, `height`, `points`, `label`, `fill`, `tone`, `at`) | yes      | 1 to 10 items | The shapes                                                                     |
| `roughness`   | number                                                                                        | no       | 0 to 3        | How rough the strokes are (default 1.2)                                        |
| `strokeWidth` | number                                                                                        | no       | 1 to 8        | Stroke width in pixels (default 4)                                             |
| `seed`        | integer                                                                                       | no       | 1 to 1000000  | Seed for the strokes (default 1)                                               |
| `stagger`     | number                                                                                        | no       | 0.05 to 2     | Seconds between shapes (default 0.4)                                           |
| `at`          | word reference                                                                                | no       |               | When the component starts: a spoken word or seconds into the scene (default 0) |
| `region`      | region                                                                                        | no       |               | Part of the safe area to fill; left and right stack in portrait and square     |

```json
{
  "shapes": [
    { "kind": "rectangle", "x": 0.05, "y": 0.3, "width": 0.3, "height": 0.4, "label": "Client" },
    {
      "kind": "arrow",
      "points": [
        { "x": 0.37, "y": 0.5 },
        { "x": 0.62, "y": 0.5 }
      ]
    },
    { "kind": "rectangle", "x": 0.65, "y": 0.3, "width": 0.3, "height": 0.4, "label": "Server" }
  ]
}
```
