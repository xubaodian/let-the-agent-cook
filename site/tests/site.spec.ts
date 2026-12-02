import { expect, test } from "@playwright/test"
import { readFile } from "node:fs/promises"

test("home, reading lists, article and case link together", async ({ page }) => {
  const broken: string[] = []
  page.on("response", (response) => {
    if (response.status() >= 400) broken.push(response.status() + " " + response.url())
  })
  await page.goto("./")
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Baodian Xu.")
  await expect(page.getByRole("link", { name: "看 Agent 回放" })).toHaveAttribute("href", /\/cases\/nigerundayo\/#replay$/)
  const cover = page.getByRole("img", { name: /紫色光纤穿过透明玻璃层/ })
  await expect(cover).toBeVisible()
  await expect.poll(() => cover.evaluate((image) => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)

  const nav = page.getByRole("navigation")
  await nav.getByRole("link", { name: "想明白" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("想明白")
  await expect(page.locator(".entry-list h3")).toHaveText([
    "从一次模型调用到 Agent Loop",
    "工具调用（Tool Calling）",
    "Agent 的上下文怎么压缩",
  ])
  const dates = await page.locator(".entry-list time").evaluateAll((items) => items.map((item) => item.getAttribute("datetime")))
  expect(dates).toEqual(["2026-11-30", "2026-12-01", "2026-12-02"])
  await page.getByRole("link", { name: /工具调用（Tool Calling）/ }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("工具调用（Tool Calling）")
  await expect(page.getByRole("link", { name: /查看实现代码/ })).toHaveAttribute("href", /\/agent\/src\/agent_cook\/core\/loop\.py$/)

  await page.getByRole("link", { name: "看网页阶段的调用" }).click()
  await expect(page).toHaveURL(/\/cases\/nigerundayo\/\?step=site#calls$/)
  await expect(page.getByRole("link", { name: /查看示例源码/ })).toHaveAttribute("href", /\/agent\/src\/agent_cook\/core\/loop\.py$/)
  await page.getByRole("link", { name: "看压缩前后的输入" }).click()
  await expect(page).toHaveURL(/\/notes\/context-compaction\/#compaction-demo$/)
  await page.getByRole("link", { name: "看视频阶段的调用" }).click()
  await expect(page).toHaveURL(/\/cases\/nigerundayo\/\?step=video#calls$/)

  await nav.getByRole("link", { name: "做出来" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("做出来")
  await expect(page.locator('main a[href*="/cases/"]')).toHaveCount(1)
  await expect(page.getByRole("link", { name: /用 Agent Cook 做完一次梗科普/ })).toBeVisible()
  expect(broken).toEqual([])
})

test("playback keeps the shareable stage current when advancing and restarting", async ({ page }) => {
  await page.goto("./cases/nigerundayo/?output=poster#replay")
  const detail = page.locator("#replay-step")
  await expect(detail.getByRole("heading")).toHaveText("查原句和不同写法")
  await expect(page.getByRole("button", { name: "上一步" })).toBeDisabled()
  await page.getByRole("button", { name: "下一步" }).click()
  await expect(detail.getByRole("heading")).toHaveText("生成 11 页 PPT")

  const poster = page.getByRole("button", { name: "改排成 A3 海报" })
  await poster.click()
  await expect(poster).toHaveAttribute("aria-current", "step")

  await page.clock.install()
  await page.getByRole("button", { name: "播放", exact: true }).click()
  await expect(page.getByRole("button", { name: "暂停", exact: true })).toBeVisible()
  await page.clock.runFor(2700)
  await expect(detail.getByRole("heading")).toHaveText("制作互动网页")
  await expect(page).toHaveURL(/\?output=poster&step=site#replay$/)
  await page.getByRole("button", { name: "暂停", exact: true }).click()
  await page.clock.runFor(2700)
  await expect(detail.getByRole("heading")).toHaveText("制作互动网页")

  await page.reload()
  await expect(detail.getByRole("heading")).toHaveText("制作互动网页")
  await expect(page.getByRole("button", { name: "海报", exact: true })).toHaveAttribute("aria-pressed", "true")

  await page.getByRole("button", { name: "下一步" }).click()
  await expect(detail.getByRole("heading")).toHaveText("做成约 31 秒字幕视频")
  await expect(page.getByRole("button", { name: "下一步" })).toBeDisabled()
  await page.getByRole("button", { name: "播放", exact: true }).click()
  await expect(detail.getByRole("heading")).toHaveText("查原句和不同写法")
  await expect(page).toHaveURL(/\?output=poster&step=research#replay$/)
  await page.getByRole("button", { name: "回到开头" }).click()
  await expect(page.getByRole("button", { name: "播放", exact: true })).toBeVisible()
})

test("the original PPTX downloads from the offline-capable site", async ({ page, context }) => {
  const externalRequests: string[] = []
  await context.route(/^https?:/, async (route) => {
    if (new URL(route.request().url()).hostname === "127.0.0.1") {
      await route.continue()
    } else {
      externalRequests.push(route.request().url())
      await route.abort()
    }
  })
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto("./cases/nigerundayo/?output=deck#outputs")
  const outputs = page.getByRole("region", { name: "交付文件" })
  await expect(outputs.getByText("1 / 11", { exact: true })).toBeVisible()

  const [deck] = await Promise.all([
    page.waitForEvent("download"),
    outputs.getByRole("link", { name: /下载 PPTX/ }).click(),
  ])
  expect(deck.suggestedFilename()).toBe("deck.pptx")
  const deckBytes = await readFile(await deck.path())
  expect(deckBytes.subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 3, 4]))
  expect(deckBytes.includes(Buffer.from("ppt/slides/slide1.xml"))).toBe(true)
  expect(externalRequests).toEqual([])
  expect(errors).toEqual([])
})
