import {expect,test,type Page} from "@playwright/test"

async function setup(page:Page){
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      const action=(input as {action:string}).action
      if(action==="googleStart")return "sample"
      if(action==="googleCheck")return [{ref:"ref",name:"client_secret_demo.apps.googleusercontent.com.json"}]
      if(action==="googleConfirm"){sessionStorage.setItem("confirmed","yes");return}
      if(action==="googleStop")return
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
  const prefs={text:"",version:0,sources:[] as string[]}
  const inbox:Record<string,unknown>[]=[]
  const data:Record<string,unknown>={
    models:{chat:{default:"m",available:["m"]},image:{available:[]}},capabilities:{workspace:true,sandbox:"native"},
    projects:[],sessions:[],inbox,connections:c,personal:{goals:[],drafts:[],items:[],rules:[],connections:c,attention:prefs}
  }
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    if(path==="connections/google/client"){
      expect(req.postDataJSON()).toEqual({client_id:"fixture",secret:"mock-secret"})
      c.oauth=true
    }
    if(path==="connections/google")return route.fulfill({json:{url:"https://accounts.google.com/o/oauth2/v2/auth?state=test"}})
    if(path==="personal/attention"){
      expect(req.postDataJSON().version).toEqual(prefs.version)
      Object.assign(prefs,req.postDataJSON(),{version:prefs.version+1})
    }
    return route.fulfill({json:data[path]??{}})
  })
  await page.goto("/")
  const click=(name:string)=>page.getByRole("button",{name,exact:true}).click()
  await click("插件")
  await expect(page.getByText("Gmail",{exact:true})).toBeVisible()
  return {c,prefs,inbox,click}
}

test("shared applications import Google credentials and use one personal preference",async({page})=>{
  const {c,prefs,click}=await setup(page)
  await expect(page.getByText("Google Calendar",{exact:true})).toBeVisible()
  await expect(page.getByLabel("GitHub Token")).toHaveCount(0)
  await expect(page.getByRole("button",{name:"Google Drive"})).toBeVisible()
  await expect(page.getByRole("button",{name:"Google Tasks"})).toBeVisible()
  await page.screenshot({path:"test-results/views/account-center.png"})
  await page.getByLabel("搜索插件").fill("邮箱")
  await expect(page.getByRole("button",{name:"GitHub"})).toHaveCount(0)
  await click("Gmail")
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
  await expect(page.getByText("已连接",{exact:true})).toBeVisible()
  await click("个人助理的消息偏好")
  await expect(page.getByText("关注规则")).toHaveCount(0)
  const prompt=page.getByLabel(/希望我在什么情况下/)
  await prompt.fill("过滤广告，只保留直接找我的邮件。")
  await page.screenshot({path:"test-results/views/account-filter.png"})
  await click("记住偏好")
  await expect.poll(()=>prefs.text).toContain("过滤广告")
  expect(prefs.sources).toEqual(["gmail","calendar"])
  await prompt.fill("忽略促销")
  await click("记住偏好")
  await expect.poll(()=>prefs.version).toBe(2)
  await click("清除并停止")
  await expect.poll(()=>prefs.text).toBe("")
  await page.setViewportSize({width:390,height:800})
  await click("管理插件")
  expect(await page.locator("dialog").evaluate(d=>d.scrollWidth<=d.clientWidth)).toBeTruthy()
})

test("desktop content previews require opt-in and only include new model matches",async({page})=>{
  const {click,inbox}=await setup(page)
  const toast=()=>page.evaluate(()=>sessionStorage.getItem("toast"))
  const match={kind:"match",seen:0,title:"会议时间",message:"Gmail · Lin\n原文摘录 · 请确认时间",created_at:new Date().toISOString()}
  await click("消息偏好")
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

test("personal mode waits for confirmation before launching Google authorization",async({page})=>{
  const {click}=await setup(page)
  await click("Gmail")
  await click("打开 Google 并检测下载")
  await expect(page.getByText("client_secret_demo.apps.googleusercontent.com.json")).toBeVisible()
  expect(await page.evaluate(()=>sessionStorage.getItem("confirmed"))).toBeNull()
  expect(await page.evaluate(()=>sessionStorage.getItem("opened"))).toBeNull()
  await page.screenshot({path:"test-results/views/google-quick.png"})
  await click("确认并授权")
  await expect(page.getByText(/等待授权/)).toBeVisible()
  expect(await page.evaluate(()=>sessionStorage.getItem("confirmed"))).toBe("yes")
  expect(await page.evaluate(()=>sessionStorage.getItem("opened"))).toContain("https://accounts.google.com/")
})
