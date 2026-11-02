import { expect, test } from "@playwright/test";

import { configureBrowser, registerApi } from "../../support/browser-auth.js";
import {
  INGESTION_TIMEOUT_MS,
  KNOWLEDGE_FIXTURE_PAGE,
  KNOWLEDGE_FIXTURE_TITLE,
  SAMPLE_NOTES,
  waitForReady,
} from "../../support/knowledge.js";

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a user adds a web page from the fixture site and sees it become ready with a preview", async ({
  page,
}) => {
  test.setTimeout(INGESTION_TIMEOUT_MS * 2);
  await registerApi(page);
  await page.goto("/knowledge");
  await expect(page.getByRole("region", { name: "No sources yet" })).toBeVisible();

  await page.getByRole("textbox", { name: "Web page address" }).fill(KNOWLEDGE_FIXTURE_PAGE);
  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await waitForReady(page, new RegExp(KNOWLEDGE_FIXTURE_TITLE));

  const table = page.getByRole("table", { name: "Knowledge sources" });
  const row = table.getByRole("row", { name: new RegExp(KNOWLEDGE_FIXTURE_TITLE) });
  await expect(row.getByText("Web page", { exact: true })).toBeVisible();
  await expect(page.getByText("You are using 1 of 50 sources.")).toBeVisible();

  await row.getByRole("button", { name: `Preview ${KNOWLEDGE_FIXTURE_TITLE}` }).click();
  const preview = page.getByRole("dialog", { name: `Preview of ${KNOWLEDGE_FIXTURE_TITLE}` });
  await expect(
    preview.getByRole("list", { name: "Extracted passages" }).getByText(/recursive resolver walks/),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(preview).toBeHidden();

  await row.getByRole("button", { name: `Delete ${KNOWLEDGE_FIXTURE_TITLE}` }).click();
  await page
    .getByRole("alertdialog", { name: "Delete this source?" })
    .getByRole("button", { name: "Delete source", exact: true })
    .click();
  await expect(page.getByRole("region", { name: "No sources yet" })).toBeVisible();
});

test("adding the same web page twice is refused with a clear message", async ({ page }) => {
  test.setTimeout(INGESTION_TIMEOUT_MS * 2);
  await registerApi(page);
  await page.goto("/knowledge");
  const address = page.getByRole("textbox", { name: "Web page address" });

  await address.fill(KNOWLEDGE_FIXTURE_PAGE);
  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await waitForReady(page, new RegExp(KNOWLEDGE_FIXTURE_TITLE));
  await address.fill(KNOWLEDGE_FIXTURE_PAGE);
  await page.getByRole("button", { name: "Add page", exact: true }).click();

  await expect(page.getByRole("form", { name: "Add a web page" }).getByRole("alert")).toContainText(
    "This page is already in your library.",
  );
});

test("web addresses that are not https are refused before anything is sent", async ({ page }) => {
  await registerApi(page);
  await page.goto("/knowledge");

  await page.getByRole("textbox", { name: "Web page address" }).fill("http://example.com/page");
  await page.getByRole("button", { name: "Add page", exact: true }).click();

  await expect(
    page.getByText("Only https addresses can be added. Use the secure version of the page."),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: "No sources yet" })).toBeVisible();
});

test("a user uploads a Markdown document and it becomes ready", async ({ page }) => {
  test.setTimeout(INGESTION_TIMEOUT_MS * 2);
  await registerApi(page);
  await page.goto("/knowledge");

  await page.getByLabel("Document", { exact: true }).setInputFiles({
    name: "binary-search.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(SAMPLE_NOTES),
  });
  await page.getByRole("textbox", { name: "Title (optional)" }).fill("E2E binary search notes");
  await page.getByRole("button", { name: "Upload document", exact: true }).click();

  await waitForReady(page, /E2E binary search notes/);
  const row = page
    .getByRole("table", { name: "Knowledge sources" })
    .getByRole("row", { name: /E2E binary search notes/ });
  await expect(row.getByText("Document", { exact: true })).toBeVisible();
});

test("an unsupported file type is refused in the form", async ({ page }) => {
  await registerApi(page);
  await page.goto("/knowledge");

  await page.getByLabel("Document", { exact: true }).setInputFiles({
    name: "page.html",
    mimeType: "text/html",
    buffer: Buffer.from("<p>hello</p>"),
  });
  await page.getByRole("button", { name: "Upload document", exact: true }).click();

  await expect(
    page.getByText("This file type is not supported. Choose PDF, DOCX, Markdown or plain text."),
  ).toBeVisible();
});
