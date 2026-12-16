// Exercise the packaged main process, renderer and Python bridge on the macOS runner.
import { _electron as electron, expect } from "@playwright/test"
import path from "node:path"

const [executablePath, profile] = process.argv.slice(2)
const desktop = await electron.launch({
  executablePath,
  args: ["--user-data-dir=" + path.join(profile, "user data")],
  env: {...process.env, OPENROUTER_MODEL: "fixture/chat", OPENROUTER_API_KEY: ""},
  timeout: 45000
})
try {
  expect(await desktop.evaluate(({app}) => app.isPackaged)).toBe(true)
  const page = await desktop.firstWindow({timeout: 30000})
  await page.getByRole("heading", {name: "连接 OpenRouter", exact: true}).waitFor({timeout: 30000})
  const runtime = await page.evaluate(async () => (await window.cook.call({action: "status"})).runtime)
  expect(runtime).toBe("内置环境")
  console.log("Packaged Mac app opened the setup screen with the bundled engine.")
} finally {
  await desktop.close()
}
