import {expect,test} from "@playwright/test"

test("create session, reconnect to service and reference submitted content", async({page})=>{
  let done=false, created=false
  const errors:string[]=[]
  page.on("pageerror",e=>errors.push(e.message))
  await page.route("**/v1/**",async route=>{
    const req=route.request(), path=new URL(req.url()).pathname.slice(4)
    expect(req.headers().authorization).toBe("Bearer demo")
    if(path==="sessions"&&req.method()==="POST"){
      created=true
      return route.fulfill({json:{id:"s"}})
    }
    if(path==="runs"){
      expect(req.postDataJSON()).toMatchObject({session_id:"s",task:"写一份摘要"})
      return route.fulfill({json:{run_id:"r"}})
    }
    if(path==="runs/r/events"){
      done=true
      return route.fulfill({contentType:"text/event-stream",body:'data: {"seq":1,"type":"message.delta","data":{"text":"准备"}}\n\n'})
    }
    if(path==="runs/r/artifacts/a")return route.fulfill({contentType:"text/markdown",body:"# 这是预览"})
    const response:Record<string,unknown>={
      personal:{goals:[],rules:[],items:[],drafts:[],connections:{google:false,github:false,recipients:[],oauth:false}},
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},
      capabilities:{workspace:true,sandbox:"native"},projects:[],
      sessions:created?[{id:"s",name:"摘要",project_id:null}]:[],
      "sessions/s":[{run_id:"r",model:"test",task:"写一份摘要",status:done?"succeeded":"running",
        text:done?"**已交付**":"",artifacts:done?[{id:"a",path:"r-artifacts/b/notes.md"}]:[]}]
    }
    return route.fulfill({json:response[path]??[]})
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  await page.getByText("连接工作区").click()
  await page.getByText("定时任务",{exact:true}).click()
  await page.getByText("新建定时任务").click()
  await expect(page.getByLabel("频率")).toHaveValue("weekdays")
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByText("个人助理",{exact:true}).click()
  await page.getByRole("button",{name:"关注规则",exact:true}).click()
  await page.getByText("连接应用",{exact:true}).click()
  await expect(page.getByText("GitHub · 未连接")).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.locator(".input textarea").fill("写一份摘要")
  await page.getByLabel("发送").click()
  await expect(page.locator("strong")).toHaveText("已交付")
  await page.locator(".assets button").click()
  await expect(page.locator(".sheet h1")).toHaveText("这是预览")
  await page.getByText("引用此版本").click()
  await expect(page.locator(".input textarea")).toHaveValue(/@notes.md/)
  await page.setViewportSize({width:390,height:800})
  await page.getByTitle("关闭预览").click()
  expect(await page.evaluate(()=>document.body.scrollWidth)).toBeLessThanOrEqual(390)
  expect(errors).toEqual([])
})
