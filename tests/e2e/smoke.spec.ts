import { expect, test } from "@playwright/test";

const HERO_HEADING = "Create stunning explainer videos from one question";

test("home page presents the product", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveTitle(/Motionile/);
  await expect(page.getByRole("heading", { level: 1, name: HERO_HEADING })).toBeVisible();
  await expect(page.getByRole("link", { name: "Start creating" }).first()).toHaveAttribute(
    "href",
    "/register",
  );
});

test("the gallery link opens the explore page", async ({ page }) => {
  await page.goto("/");

  await page.getByRole("link", { name: "Explore the gallery" }).click();

  await expect(page).toHaveURL(/\/explore$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Explore the gallery and see ideas come alive" }),
  ).toBeVisible();
});
