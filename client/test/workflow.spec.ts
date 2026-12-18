import {test,expect} from "@playwright/test"

test("extract an editable workflow from a chat and explicitly schedule its verified version",async({page})=>{
  let saved=false,schedule=false,requests=0
  const draft={name:"区域周报",steps:[
    {title:"整理",instructions:"汇总 {{地区}} 的上周数据",output:"数据摘要",file:false},
    {title:"撰写",instructions:"对照原始数据核对",output:"一页报告",file:true}],
    timing:{frequency:"weekly",weekday:2,clock:"15:30"}}
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    if(path==="runs/r/events")return route.fulfill({contentType:"text/event-stream",body:""})
    if(path==="workflows/draft"){
      requests++
      expect(req.postDataJSON().session_id).toBe("s")
      if(requests>1){
        expect(req.postDataJSON().previous.name).toBe("区域周报")
        expect(req.postDataJSON().prompt).toBe("改名为海外周报")
      }
      return route.fulfill({json:{...draft,name:requests===1?draft.name:"海外周报"}})
    }
    if(path==="workflows"&&req.method()==="POST"){
      expect(req.postDataJSON()).toMatchObject({source:"s",model:"m",extensions:{skills:[],plugins:[],mcp_tools:[]}})
      expect(req.postDataJSON().draft.steps[0].output).toBe("已核查的摘要")
      saved=true
      return route.fulfill({json:{id:"w",revision:1}})
    }
    if(path==="schedules"&&req.method()==="POST"){
      expect(req.postDataJSON()).toMatchObject({workflow:{id:"w",revision:1,values:{"地区":"华东"}},frequency:"weekly",weekday:2,clock:"15:30"})
      schedule=true
      return route.fulfill({json:{id:"schedule"}})
    }
    expect(req.method()).toBe("GET")
    const responses:Record<string,unknown>={
      models:{chat:{default:"m",available:["m"]},image:{available:[]}},
      capabilities:{workflows:true,workspace:true,sandbox:"native"},
      sessions:[{id:"s",name:"销售分析",project_id:null}],
      "sessions/s":[{run_id:"r",model:"m",status:"succeeded",task:"写区域周报",text:"已完成",artifacts:[]}]
    }
    return route.fulfill({json:responses[path]??[]})
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  const click=(name:string)=>page.getByRole("button",{name,exact:true}).click()
  await click("连接工作区")
  await click("销售分析")
  await click("生成工作流")
  await click("生成草稿")
  await expect(page.getByLabel("工作流名称")).toHaveValue("区域周报")
  await page.getByLabel("从对话提取步骤").fill("改名为海外周报")
  await click("按说明修改草稿")
  await expect(page.getByLabel("工作流名称")).toHaveValue("海外周报")
  await page.getByLabel("验收要求").first().fill("已核查的摘要")
  expect(saved||schedule).toBe(false)
  await click("保存工作流")
  await page.getByLabel("地区",{exact:true}).fill("华东")
  await expect(page.getByText("汇总 华东 的上周数据")).toBeVisible()
  expect(saved).toBe(true)
  expect(schedule).toBe(false)
  await click("设为定时任务")
  await expect(page.getByLabel("频率")).toHaveValue("weekly")
  await expect(page.getByLabel("运行时间")).toHaveValue("15:30")
  expect(schedule).toBe(false)
  await click("保存计划")
  await expect.poll(()=>schedule).toBe(true)
})
