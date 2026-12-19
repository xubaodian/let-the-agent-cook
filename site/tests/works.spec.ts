import { expect, test } from "@playwright/test"

test("browse, filter, flip a deck and follow its replay under either site base", async ({ page }) => {
  await page.goto("./")
  await expect(page.locator(".home-works .work-link")).toHaveCount(3)
  await page.getByRole("navigation").getByText("作品展").click()
  await page.getByRole("button", { name: "PPT", exact: true }).click()
  await page.reload()
  await expect(page.getByRole("button", { name: "PPT", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(page.locator('.work-link[data-kind="website"]').first()).toBeHidden()
  await page.locator('a[href$="/works/nigerundayo-deck/"]').click()
  await expect(page.getByText("1 / 11", { exact: true })).toBeVisible()
  await page.locator(".slide-viewer").press("ArrowRight")
  await expect(page.getByText("2 / 11", { exact: true })).toBeVisible()
  await page.getByText("看制作过程").click()
  await expect(page).toHaveURL(/cases\/nigerundayo\/\?step=deck&output=deck#replay$/)
  await expect(page.locator('#outputs button[aria-pressed=true]')).toHaveText("PPT")
})

test("all exhibition covers load, websites launch separately", async ({ page }) => {
  await page.goto("./works/")
  for (const image of await page.locator(".work-art img").all()) {
    await image.scrollIntoViewIfNeeded()
    await expect.poll(() => image.evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.locator('a[href$="/works/nigerundayo-story/"]').click()
  await expect(page.locator("iframe")).toHaveCount(0)
  await expect(page.getByText("打开网站")).toHaveAttribute("href", /\/replays\/nigerundayo\/story\/index.html$/)
})
