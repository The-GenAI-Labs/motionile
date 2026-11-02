import { expect, type Page } from "@playwright/test";

export const KNOWLEDGE_FIXTURE_ORIGIN =
  process.env["KNOWLEDGE_FIXTURE_ORIGIN"] ?? "http://127.0.0.1:8765";
export const KNOWLEDGE_FIXTURE_PAGE = `${KNOWLEDGE_FIXTURE_ORIGIN}/dns-guide.html`;
export const KNOWLEDGE_FIXTURE_TITLE = "How DNS resolution works";
export const INGESTION_TIMEOUT_MS = 90000;

export const SAMPLE_NOTES = [
  "# Binary search notes",
  "",
  "Binary search finds a target in a sorted array by repeatedly halving the range that can",
  "still contain it. Compare the target with the middle element, discard the half that cannot",
  "hold the target, and continue until the range is empty or the target is found.",
  "",
  "## Complexity",
  "",
  "Each step halves the remaining range, so the running time is logarithmic in the number of",
  "elements. The array must already be sorted, otherwise discarding half of it is not safe.",
].join("\n");

export async function waitForReady(page: Page, rowName: string | RegExp): Promise<void> {
  const row = page.getByRole("table", { name: "Knowledge sources" }).getByRole("row", {
    name: rowName,
  });
  await expect(row.getByText("Ready", { exact: true })).toBeVisible({
    timeout: INGESTION_TIMEOUT_MS,
  });
}
