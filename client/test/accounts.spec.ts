import {expect,test,type Page} from "@playwright/test"

async function setup(page:Page){
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      if((input as {action:string}).action==="showInbox")sessionStorage.setItem("raised","yes")
      return {runtime:"开发环境",office:true,sources:{openrouter:"configured"},chat:"m",chats:["m"],images:[],image:"",turns:300}
    }}
    window.open=url=>{sessionStorage.setItem("opened",String(url));return null}
    Object.defineProperty(window,"Notification",{value:class{
      static permission="granted"
      static async requestPermission(){return "granted"}
      onclick?:()=>void
      close(){}
      constructor(title:string,options:{body:string}){
        sessionStorage.setItem("toast",title+" "+options.body)
        sessionStorage.setItem("count",String(Number(sessionStorage.getItem("count"))+1))
        window.addEventListener("test-open",()=>this.onclick?.(),{once:true})
      }
    }})
  })
  const c={local:true,manageGoogle:true,manageGitHub:true,google:false,github:false,oauth:false,recipients:[]}
  const rules:Record<string,unknown>[]=[]
  const inbox:Record<string,unknown>[]=[]
  const data:Record<string,unknown>={
    models:{chat:{default:"m",available:["m"]},image:{available:[]}},capabilities:{workspace:true,sandbox:"native"},
    projects:[],sessions:[],inbox,personal:{goals:[],drafts:[],items:[],rules,connections:c}
  }
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    if(path==="connections/google/client"){
      expect(req.postDataJSON()).toEqual({client_id:"fixture",secret:"mock-secret"})
      c.oauth=true
    }
    if(path==="connections/google")return route.fulfill({json:{url:"https://accounts.google.com/o/oauth2/v2/auth?state=test"}})
    if(path==="connections/github"){
      expect(req.postDataJSON()).toEqual({token:"mock-token"})
      c.github=true
    }
    if(path==="watches")rules.push({id:"rule",...req.postDataJSON()})
    if(path==="watches/rule"&&req.method()==="PUT")Object.assign(rules[0],req.postDataJSON())
    return route.fulfill({json:data[path]??{}})
  })
  await page.goto("/")
  const click=(name:string)=>page.getByRole("button",{name,exact:true}).click()
  await click("账号与连接")
  await expect(page.getByText("Gmail",{exact:true})).toBeVisible()
  return {c,rules,inbox,click}
}

test("account center imports desktop Google credentials and edits source-specific rules",async({page})=>{
  const {c,rules,click}=await setup(page)
  await expect(page.getByText("Google 日历",{exact:true})).toBeVisible()
  await expect(page.getByLabel("GitHub Token")).toBeVisible()
  await page.screenshot({path:"test-results/views/account-center.png"})
  await click("连接 Google")
  const upload=page.getByLabel("Google 桌面应用凭据")
  const file=(json:object)=>({name:"client.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(json))})
  await upload.setInputFiles(file({web:{client_id:"invalid"}}))
  await expect(page.getByRole("alert")).toContainText("桌面应用")
  expect(c.oauth).toBe(false)
  await upload.setInputFiles(file({installed:{client_id:"fixture",client_secret:"mock-secret",auth_uri:"https://example.org"}}))
  await expect(page.getByText(/等待授权/)).toBeVisible()
  expect(await page.evaluate(()=>sessionStorage.getItem("opened"))).toBe("https://accounts.google.com/o/oauth2/v2/auth?state=test")
  expect(await page.evaluate(()=>JSON.stringify(localStorage))).not.toContain("mock-secret")
  c.google=true
  await page.evaluate(()=>window.dispatchEvent(new Event("focus")))
  await expect(page.getByRole("button",{name:"筛选日程"})).toBeVisible()
  await page.getByLabel("GitHub Token").fill("mock-token")
  await click("验证并连接 GitHub")
  await expect(page.getByText("GitHub · 已连接")).toBeVisible()
  await click("筛选邮件")
  await expect(page.getByLabel("检查频率")).toHaveValue("1")
  await expect(page.getByLabel("过滤原则")).toHaveValue(/过滤广告/)
  await page.getByLabel("检查频率").selectOption("2")
  await page.getByLabel("过滤原则").fill("过滤广告，只保留直接找我的邮件。")
  await page.screenshot({path:"test-results/views/account-filter.png"})
  await click("开始关注")
  await expect(page.getByText("已添加，可在下方立即检查。")).toBeVisible()
  expect(rules).toEqual([{id:"rule",mode:"semantic",source:"gmail",interval_hours:2,review_limit:12,
    goal_id:null,keyword:"过滤广告，只保留直接找我的邮件。"}])
  await click("编辑规则")
  await page.locator("section").getByLabel("检查频率").selectOption("1")
  await page.locator("section").getByLabel("过滤原则").fill("忽略促销")
  await click("保存修改")
  await expect(page.getByText("忽略促销",{exact:true})).toBeVisible()
  expect(rules[0]).toMatchObject({interval_hours:1,review_limit:24,keyword:"忽略促销"})
  await click("消息来源")
  await click("筛选通知")
  await expect(page.getByLabel("消息来源")).toHaveValue("github")
  await expect(page.getByLabel("过滤原则")).toHaveValue(/评审/)
  await page.setViewportSize({width:390,height:800})
  await click("消息来源")
  expect(await page.locator("dialog").evaluate(d=>d.scrollWidth<=d.clientWidth)).toBeTruthy()
})

test("desktop content previews require opt-in and only include new model matches",async({page})=>{
  const {click,inbox}=await setup(page)
  const toast=()=>page.evaluate(()=>sessionStorage.getItem("toast"))
  const match={kind:"match",seen:0,title:"会议时间",message:"Gmail · Lin\n原文摘录 · 请确认时间",created_at:new Date().toISOString()}
  await click("开启桌面通知")
  await page.getByTitle("关闭",{exact:true}).click()
  inbox.push({...match,id:"1"})
  await page.locator("nav").getByRole("button",{name:/收件箱/}).click()
  await expect.poll(toast).toContain("1 条新动态")
  expect(await toast()).not.toContain("Lin")
  await page.getByLabel(/显示智能筛选/).check()
  await page.getByTitle("关闭",{exact:true}).click()
  inbox.push({...match,id:"2",kind:"follow",title:"不应展示"},{...match,id:"3"})
  await page.locator("nav").getByRole("button",{name:/收件箱/}).click()
  await expect.poll(toast).toContain("Lin")
  expect(await toast()).toContain("请确认时间")
  expect(await toast()).not.toContain("不应展示")
  await page.getByTitle("关闭",{exact:true}).click()
  await page.evaluate(()=>window.dispatchEvent(new Event("test-open")))
  await expect(page.getByRole("dialog",{name:"收件箱"})).toBeVisible()
  expect(await page.evaluate(()=>sessionStorage.getItem("count"))).toBe("2")
  expect(await page.evaluate(()=>sessionStorage.getItem("raised"))).toBe("yes")
})
