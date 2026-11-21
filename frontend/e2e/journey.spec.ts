// Full journey (spec 13): register -> login -> shorten -> open short link -> see the
// click -> edit destination -> delete -> restore -> logout. Uses a fresh throwaway
// account each run; nothing existing is touched.
import { expect, test, type Page } from "@playwright/test";

const SHOTS = process.env.E2E_SHOTS_DIR; // optional: save screenshots for design review
const stamp = process.env.E2E_STAMP ?? Date.now().toString(36);
const skipRegister = process.env.E2E_SKIP_REGISTER === "1";
const email = `e2e-${stamp}@example.com`;
const password = `Pw-${stamp}-correct-horse`;
const alias = `e2e-${Date.now().toString(36)}`; // fresh per run, even when reusing an account

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

test("full user journey", async ({ page, request }) => {
  const consoleErrors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });

  // Protected route redirects to login.
  await page.goto("/app/");
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();
  await shot(page, "01-login");

  // Register (client validation first).
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Enter your name.")).toBeVisible();
  await shot(page, "02-register-errors");
  if (skipRegister) {
    await page.getByRole("link", { name: "Log in" }).click();
    await page.getByLabel("Email").fill(email);
  } else {
    await page.getByLabel("Name").fill("Ada Lovelace");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Create account" }).click();
    // Generic 202 -> login with notice and prefilled email.
    await expect(page.getByText("Registration received. Log in to continue.")).toBeVisible();
    await expect(page.getByLabel("Email")).toHaveValue(email);
  }

  // Wrong password is a generic 401.
  await page.getByLabel("Password").fill("definitely-wrong");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();

  // Empty dashboard invites the first link.
  // Lazy chart page: the first dev-server load can be slow, so allow more time.
  await expect(page.getByRole("heading", { name: "Hello, Ada" })).toBeVisible({ timeout: 20_000 });
  if (!skipRegister) {
    await expect(page.getByText("Shorten your first link")).toBeVisible();
    await shot(page, "03-dashboard-empty");
  }

  // Create: server-side validation surfaces inline (credentials in URL are rejected).
  await page.getByRole("link", { name: "Create link" }).first().click();
  await page.getByLabel("Destination URL").fill("https://user:pw@example.com/");
  await page.getByRole("button", { name: "Shorten link" }).click();
  await expect(page.getByText("URLs with a username or password are not allowed.")).toBeVisible();

  await page.getByLabel("Destination URL").fill("https://example.com/launch?utm_source=e2e");
  await page.getByLabel("Custom alias").fill(alias);
  await expect(page.getByText(`${alias} is available`)).toBeVisible();
  await page.getByLabel("Title").fill("Launch announcement");
  await shot(page, "04-create-filled");
  await page.getByRole("button", { name: "Shorten link" }).click();
  await expect(page.getByText("Your short link is ready")).toBeVisible();
  await shot(page, "05-create-done");

  // Duplicate alias -> live check says taken.
  await page.getByLabel("Custom alias").fill(alias);
  await expect(page.getByText("That alias is already taken.")).toBeVisible();

  // Open the short link through the public redirect (not the app) to record a click.
  const shortUrl = await page.locator("p", { hasText: alias }).first().innerText();
  const href = `http://${shortUrl.replace(/^Short link:\s*/, "").trim()}`;
  const redirect = await request.get(href, { maxRedirects: 0, headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36" } });
  expect(redirect.status()).toBe(302);
  expect(redirect.headers()["location"]).toBe("https://example.com/launch?utm_source=e2e");

  // My links: search finds it, clicks column shows the click.
  await page.getByRole("link", { name: "My links" }).click();
  await page.getByRole("searchbox", { name: "Search links" }).fill(alias);
  const row = page.getByRole("row", { name: new RegExp(alias) });
  await expect(row).toBeVisible();
  await expect(row.getByRole("cell", { name: "1", exact: true })).toBeVisible({ timeout: 10_000 });
  await shot(page, "06-links");

  // Details: analytics show the click; edit destination creates v2.
  await row.getByRole("link", { name: alias }).click();
  await expect(page.getByRole("heading", { name: "Launch announcement" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Clicks over time")).toBeVisible();
  await expect(page.locator("dd").filter({ hasText: /^1$/ }).first()).toBeVisible();
  await page.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit link" });
  await dialog.getByLabel("Destination URL").fill("https://example.com/launch-v2");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Destination updated to v2.")).toBeVisible();
  await expect(page.getByText("was https://example.com/launch?utm_source=e2e")).toBeVisible();
  await shot(page, "07-detail");

  // Delete -> deleted state -> restore.
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete link" }).click();
  await expect(page.getByText(/This link is deleted and doesn't redirect/)).toBeVisible();
  const gone = await request.get(href, { maxRedirects: 0 });
  expect(gone.status()).toBe(410);
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(page.getByText("Link restored. It redirects again.")).toBeVisible();

  // Dashboard now has data.
  await page.getByRole("link", { name: "Dashboard", exact: true }).click();
  await expect(page.getByText("Clicks, last 30 days", { exact: true })).toBeVisible();
  await expect(page.getByText(/^Daily clicks across your .*most-clicked links?, UTC, bots excluded$/)).toBeVisible();
  await expect(page.getByRole("link", { name: `/${alias}` }).first()).toBeVisible();
  await page.waitForLoadState("networkidle");
  await shot(page, "08-dashboard");

  // Settings: mismatched confirmation is caught client-side.
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Current password").fill(password);
  await page.getByLabel("New password", { exact: true }).fill("another-password-1");
  await page.getByLabel("Confirm new password").fill("nope");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("The passwords don't match.")).toBeVisible();
  await shot(page, "09-settings");

  // Logout -> protected routes go back to login.
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page.getByText("You've been logged out.")).toBeVisible();
  await page.goto("/app/links");
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();

  // Browsers log every non-2xx fetch; 401/403/422 above are deliberate test steps.
  expect(consoleErrors.filter((e) => !/status of (401|403|422)/.test(e))).toEqual([]);
});

test("mobile layout @mobile", async ({ page }) => {
  // Reuses the account the desktop journey created (same E2E_STAMP, runs after it).
  await page.goto("/app/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Hello, Ada" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await shot(page, "m1-dashboard");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("link", { name: "My links" }).click();
  await expect(page.getByRole("heading", { name: "My links" })).toBeVisible();
  await shot(page, "m2-links");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
