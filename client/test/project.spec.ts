import {expect,test} from "@playwright/test"

test("previewing a goal stays read-only, starting a card shows the verified team plan", async({page})=>{
  const card={id:"card",title:"整理来源",details:"验证引用",status:"todo",goal_id:"g"}
  const steps=[{id:"review",task:"检查两个来源",status:"done",owner:"worker",after:[],attempts:1,result:"两个来源一致",files:[]}]
  let adopted=false,started=false
  await page.route("**/v1/**",async route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname.slice(4)
    if(path==="projects/p/goals/g/plan")return route.fulfill({json:{steps:[card]}})
    if(path==="projects/p/goals/g/adopt"){
      expect(url.searchParams.has("execute")).toBeFalsy()
      adopted=true
      return route.fulfill({json:{ok:true}})
    }
    if(path==="projects/p/tasks/card/start"){
      expect(url.searchParams.get("planning")).toBe("true")
      started=true
      return route.fulfill({json:{session_id:"s",run_id:"r"}})
    }
    if(path==="runs/r/events"){
      const events=[
        {seq:1,type:"team.updated",data:{steps:[],remaining:60,verified:""}},
        {seq:2,type:"team.message",data:{from:"review",to:"lead",text:"引用无误"}},
        {seq:3,type:"team.updated",data:{steps,remaining:58,verified:"已核对原文"}}
      ]
      return route.fulfill({contentType:"text/event-stream",body:events.map(e=>"data: "+JSON.stringify(e)+"\n\n").join("")})
    }
    const responses:Record<string,unknown>={
      capabilities:{projects:true,planning:true,workspace:true,sandbox:"native"},
      models:{chat:{default:"m",available:["m"]},image:{available:[]}},
      projects:[{id:"p",name:"资料项目",archived:0,instructions:""}],
      "projects/p/home":{tasks:adopted?[card]:[],goals:[{id:"g",text:"完成分析"}],schedules:[],
        config:{paths:[],file_ids:[],model:"m",directory:""},inputs:[],deliveries:[]},
      sessions:started?[{id:"s",name:card.title,project_id:"p"}]:[],
      "sessions/s":[{run_id:"r",model:"m",status:"succeeded",task:card.title,text:"交付完成",artifacts:[],planning:true}]
    }
    return route.fulfill({json:responses[path]??[]})
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  await page.getByText("连接工作区").click()
  await page.getByRole("button",{name:"资料项目",exact:true}).click()
  await page.getByText("拆解目标").click()
  await expect(page.getByText("建议计划 · 1 项")).toBeVisible()
  expect(adopted||started).toBeFalsy()
  await page.getByText("加入看板").click()
  await page.getByLabel(/执行时启用规划/).check()
  expect(started).toBeFalsy()
  await page.getByRole("button",{name:"执行",exact:true}).click()
  await expect(page.getByText("1 / 1 完成")).toBeVisible()
  await expect(page.getByText(/已核对原文/)).toBeVisible()
  await page.getByText(/协作消息/).click()
  await expect(page.getByText(/引用无误/)).toBeVisible()
  await page.getByText(/检查两个来源/).click()
  await expect(page.getByText("两个来源一致")).toBeVisible()
})
