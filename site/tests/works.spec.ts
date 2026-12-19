import { expect, test } from "@playwright/test"
import { readFileSync, readdirSync } from "node:fs"

// Only the owner's catalogue defines the gallery. Replay assets never imply inclusion.
const directory = "src/content/works"
const entries = readdirSync(directory).filter(name => name.endsWith(".json")).map(name => ({
  id: name.slice(0, -5),
  data: JSON.parse(readFileSync(directory + "/" + name, "utf8")),
}))

test("only explicitly selected works appear in the gallery and on the home page", async ({ page }) => {
  const errors: string[] = []
  page.on("pageerror", error => errors.push(error.message))
  await page.goto("./")
  const featured = entries.filter(entry => entry.data.featured)
  await expect(page.locator(".home-works")).toHaveCount(featured.length ? 1 : 0)
  await expect(page.locator(".home-works .work-link")).toHaveCount(Math.min(3, featured.length))
  for (const link of await page.locator(".home-works .work-link").all()) {
    const href = await link.getAttribute("href")
    expect(featured.some(entry => href?.endsWith("/works/" + entry.id + "/"))).toBe(true)
  }

  await page.getByRole("navigation").getByText("作品展").click()
  await expect(page.getByRole("heading", { name: "作品展" })).toBeVisible()
  await expect(page.locator(".work-link")).toHaveCount(entries.length)
  if (!entries.length) {
    await expect(page.getByText("暂无展出作品。")).toBeVisible()
    await expect(page.locator(".work-filters, .work-grid")).toHaveCount(0)
  } else {
    for (const { id, data } of entries) {
      const card = page.locator('a[href$="/works/' + id + '/"]')
      await expect(card.locator("h3")).toHaveText(data.title)
      const image = card.locator("img")
      await image.scrollIntoViewIfNeeded()
      await expect.poll(() => image.evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
    }
    const kind = entries[0].data.kind
    const button = page.locator('button[data-filter="' + kind + '"]')
    await button.click()
    await page.reload()
    await expect(button).toHaveAttribute("aria-pressed", "true")
    await expect(page.locator(".work-link:visible")).toHaveCount(entries.filter(e => e.data.kind === kind).length)
    await page.locator(".work-link:visible").first().click()
    await expect(page.locator(".work-detail")).toBeVisible()
    await expect(page.locator("iframe")).toHaveCount(0)
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect(errors).toEqual([])
})

test("case materials still work directly without a gallery listing", async ({ page, request }) => {
  const story = await request.get("./replays/nigerundayo/story/index.html")
  expect(story.status()).toBe(200)
  expect(story.headers()["content-type"]).toContain("text/html")
  await page.goto("./cases/nigerundayo/?step=deck&output=deck#replay")
  const outputs = page.locator("#outputs")
  await expect(outputs.locator("button[aria-pressed=true]")).toHaveText("PPT")
  await expect(outputs.getByText("1 / 11", { exact: true })).toBeVisible()
  await outputs.locator(".slide-viewer").press("ArrowRight")
  await expect(outputs.getByText("2 / 11", { exact: true })).toBeVisible()
})
