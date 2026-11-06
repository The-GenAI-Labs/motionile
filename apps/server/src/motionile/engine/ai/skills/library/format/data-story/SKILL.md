---
name: data-story
description: Narrative chart video built only from a data table the user typed into the job or from figures in cited sources - one headline finding, the chart that proves it, context and caveats. Every plotted value and stated number must trace back to that table or a cited passage. Use for survey results, quarterly metrics, trends, rankings in a dataset and "what the numbers show" requests.
metadata:
  layer: format
  format:
    duration_presets: [30, 45, 60, 90]
    default_aspects: ["16:9"]
    fields_kind: data_table
    promotional: false
    hook_window_ms: 3000
    max_media_requests: 2
---

# Data story

## When to use

The user supplies data and wants it explained: a table in the job fields (columns, rows and a source note), optionally with attached or cited sources. The video tells one story the data supports, not every number in the table.

## Structure

1. Headline: the main finding in one sentence, as a statement the chart will prove.
2. Setup: what was measured, over what period, from which source (the source note as given).
3. Chart: one or two scenes that build the chart from the table, the key value highlighted.
4. Context: what explains the pattern, only from the input or sources; otherwise say the data does not show why.
5. Caveat: sample, period, missing values or what the data cannot tell.
6. Takeaway: restate the finding.

## Charts

- Plot only values in the table, exactly as given; never interpolate, extrapolate, round differently or add rows.
- Choose the chart for the question: change over time is a line, comparison is bars, parts of a whole are a stacked bar (avoid pie charts beyond four parts).
- Axes start at zero for bars; label units and the period; show the source note on the chart scene.
- Highlight one value or one series; grey the rest.
- Charts are drawn as code with the data-chart visual skill, never as images.

## Pacing

- Build the chart in the order the viewer should read it: axes, then the series, then the highlight.
- Give the highlight its own beat; the narration names the number as it appears.

## Hook

The first sentence lands within 3 seconds: eight words or fewer, on screen from the first frame. Lead with the finding ("Rainfall fell for the third year."), not with "let's look at the data".

## Call to action

None. End on the takeaway.

## Durations and aspects

Presets: 30, 45, 60 and 90 seconds. Default aspect 16:9; in 9:16 rotate bar charts to horizontal bars.

## Honesty

- Every number in the narration or on screen comes from the table, from a percentage or difference computed directly from two table values, or from a cited source. Record each one in the claim list: table values are `user_input`, attached documents `knowledge_chunk`, cited pages `web_source`.
- Show a computed figure together with the values it was computed from.
- Correlation is not causation; say so when the table shows two series moving together.
- Never invent data points, trends, forecasts, benchmarks or comparisons with data not provided.
- If the table cannot support a story the user asked for, say what it does show instead.

## Media

At most two media requests, decorative only: a background that sets the topic (fields, a city at dusk). No images that contain numbers, charts, text, people or logos.

## Worked example

Table: columns "Year", "Rainfall (mm)"; rows 2021 / 820, 2022 / 760, 2023 / 690; source note "District weather office annual report".

- Scene `headline`: on screen "Rainfall fell three years in a row"; narration "Rainfall fell for the third year."
- Scene `setup`: annual rainfall in millimetres, 2021 to 2023, with the source note.
- Scene `chart`: bars rise for 2021, 2022 and 2023; 690 is highlighted.
- Scene `change`: 820 down to 690 shown together with the drop of 130 millimetres.
- Scene `caveat`: three years is a short series; one station.
- Scene `takeaway`: "Less rain each year since 2021."

Claims: each table value as `user_input` with its scenes; the 130 difference cites the two values.

## Don't

- Plot or say a number that is not in the table or a source.
- Extend the trend into the future.
- Use 3D charts, truncated bar axes or dual axes that exaggerate.
- Hide the source note.
