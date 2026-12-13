// Smoke-test the packaged renderer against the real local Python service. No LLM call.
import { _electron as electron, expect } from "@playwright/test"
import {mkdtemp, rm} from "node:fs/promises"
import {tmpdir} from "node:os"
import path from "node:path"

const data=await mkdtemp(path.join(tmpdir(),"cook smoke "))
const desktop=await electron.launch({args:["--user-data-dir="+data,".","--local"],
  env:{...process.env,OPENROUTER_API_KEY:"fixture-only",OPENROUTER_MODEL:"fixture/chat"}})
try {
  const page=await desktop.firstWindow()
  page.on("pageerror",error=>console.error(error.message))
  await page.getByRole("button",{name:"新会话",exact:true}).waitFor({timeout:30000})
  await page.getByRole("button",{name:"设置与连接"}).click()
  await page.getByText("模型、密钥与运行环境").click()
  await expect(page.getByLabel("对话模型").filter({visible:true}).last()).toHaveValue("fixture/chat")
  await page.getByText("返回工作台").click()
  await page.getByTitle("新建项目").click()
  await page.getByLabel("名称",{exact:true}).fill("桌面测试")
  await page.getByRole("button",{name:"保存",exact:true}).click()
  await expect(page.locator(".tree")).toContainText("桌面测试")
  await page.getByText("定时任务",{exact:true}).click()
  await page.getByText("新建定时任务").click()
  await page.getByLabel("任务名称").fill("每日测试")
  await page.getByLabel("任务说明").fill("演练停用计划")
  await page.getByLabel("启用计划").uncheck()
  await page.getByText("保存计划").click()
  await expect(page.getByText("未启用",{exact:true})).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByRole("button",{name:"个人助理",exact:true}).click()
  await page.getByRole("button",{name:"目标",exact:true}).click()
  await page.locator("textarea[name=text]").fill("验证我的项目")
  await page.getByRole("button",{name:"保存目标"}).click()
  await expect(page.locator("section").getByText("验证我的项目")).toBeVisible()
} finally {
  await desktop.close()
  await rm(data,{recursive:true,force:true,maxRetries:3})
}
