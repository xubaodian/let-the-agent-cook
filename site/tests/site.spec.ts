import { expect, test } from "@playwright/test"
import { readFile } from "node:fs/promises"

test("home, reading lists, article and case link together", async ({ page }) => {
  const broken: string[] = []
  page.on("response", (response) => {
    if (response.status() >= 400) broken.push(response.status() + " " + response.url())
  })
  await page.goto("./")
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Baodian Xu.")
  const cover = page.getByRole("img", { name: /角色在霓虹小巷/ })
  await expect(cover).toBeVisible()
  await expect.poll(() => cover.evaluate((image) => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)

  const nav = page.getByRole("navigation")
  await nav.getByRole("link", { name: "想明白" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("想明白")
  await expect(page.getByRole("link", { name: /上下文压缩时/ })).toBeVisible()
  await page.getByRole("link", { name: /模型发出 Tool Call/ }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("模型发出 Tool Call 之后，谁在执行？")
  await expect(page.getByRole("link", { name: /查看实现代码/ })).toHaveAttribute("href", /\/agent\/src\/agent_cook\/core\/loop\.py$/)

  await page.getByRole("link", { name: "查看网页阶段的工具反馈" }).click()
  await expect(page).toHaveURL(/\/cases\/nigerundayo\/\?step=site#replay$/)
  await expect(page.getByRole("link", { name: /查看示例源码/ })).toHaveAttribute("href", /\/agent\/src\/agent_cook\/core\/loop\.py$/)
  await page.getByRole("link", { name: "看预算与检查点演示" }).click()
  await expect(page).toHaveURL(/\/notes\/context-compaction\/#what-to-keep$/)
  await page.getByRole("link", { name: "查看视频阶段的真实回放" }).click()
  await expect(page).toHaveURL(/\/cases\/nigerundayo\/\?step=video#replay$/)

  await nav.getByRole("link", { name: "做出来" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("做出来")
  await expect(page.locator('main a[href*="/cases/"]')).toHaveCount(1)
  await expect(page.getByRole("link", { name: /用 Agent Cook 做完一次梗科普/ })).toBeVisible()
  expect(broken).toEqual([])
})

test("playback allows navigation, pause, and restart", async ({ page }) => {
  await page.goto("./cases/nigerundayo/")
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
  await expect(detail.getByRole("heading")).toHaveText("制作并检查视觉小说")
  await page.getByRole("button", { name: "暂停", exact: true }).click()
  await page.clock.runFor(2700)
  await expect(detail.getByRole("heading")).toHaveText("制作并检查视觉小说")

  await page.getByRole("button", { name: "下一步" }).click()
  await expect(detail.getByRole("heading")).toHaveText("做成约 31 秒字幕视频")
  await expect(page.getByRole("button", { name: "下一步" })).toBeDisabled()
  await page.getByRole("button", { name: "播放", exact: true }).click()
  await expect(detail.getByRole("heading")).toHaveText("查原句和不同写法")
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
