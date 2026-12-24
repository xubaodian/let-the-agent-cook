import {test,expect} from "@playwright/test"

test("desktop OAuth opens the provider and waits for a verified selection before saving",async({page})=>{
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      const request=input as {action:string;url?:string}
      if(request.action==="publishLogin")sessionStorage.setItem("opened",request.url!)
      return {runtime:"开发环境",office:true,sources:{openrouter:"configured"},chat:"m",chats:["m"],images:[],image:"",turns:300}
    }}
  })
  let approved=false,saved=false,cancelled=false
  const state={account:"",repo:"",cloud:false,gallery:false,editable:true,temporary:false}
  const linked={...state,gallery:true,repo:"owner/site",githubOAuth:true,login:"owner"}
  const cloudUrl="https://dash.cloudflare.com/oauth2/device?user_code=AB12-CD34"
  const account="b".repeat(32)
  let cloudApproved=false,cloudSaved=false
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    if(path==="publications/oauth/github"&&req.method()==="POST")return route.fulfill({json:{attempt:"session"}})
    if(path==="publications/oauth/session"){
      if(req.method()==="DELETE")cancelled=true
      return route.fulfill({json:{url:"https://github.com/login/device",code:"ABCD-EFGH",
        options:approved?[{id:"owner/site",name:"owner/site"},{id:"owner/demo",name:"owner/demo"}]:[]}})
    }
    if(path==="publications/connections/github"){
      expect(req.postDataJSON()).toEqual({attempt:"session",destination:"owner/site"})
      saved=true
      return route.fulfill({json:linked})
    }
    if(path==="publications/oauth/cloudflare"&&req.method()==="POST")return route.fulfill({json:{attempt:"cloud"}})
    if(path==="publications/oauth/cloud")return route.fulfill({json:{url:cloudUrl,code:"AB12-CD34",
      options:cloudApproved?[{id:"a".repeat(32),name:"Personal"},{id:account,name:"Studio"}]:[]}})
    if(path==="publications/connections/cloudflare"){
      expect(req.postDataJSON()).toEqual({attempt:"cloud",destination:account})
      cloudSaved=true
      return route.fulfill({json:{...linked,account,cloud:true,cloudflareOAuth:true,domain:"studio.workers.dev"}})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"m",available:["m"]},image:{available:[]}},
      capabilities:{workspace:true,sandbox:"native"},projects:[],sessions:[],"publications/settings":state
    }
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  const button=(name:string)=>page.getByRole("button",{name,exact:true})
  await button("插件").click()
  await expect(button("Cloudflare")).toBeVisible()
  await button("GitHub").click()
  await button("连接 GitHub").click()
  await expect(page.getByText("ABCD-EFGH")).toBeVisible()
  expect(await page.evaluate(()=>sessionStorage.getItem("opened"))).toBe("https://github.com/login/device")
  await button("取消").click()
  await expect.poll(()=>cancelled).toBe(true)
  await button("连接 GitHub").click()
  await expect(page.getByText("ABCD-EFGH")).toBeVisible()
  approved=true
  await button("作品展仓库").click()
  await page.getByRole("option",{name:"owner/site"}).click()
  expect(saved).toBe(false)
  await button("确认绑定").click()
  await expect(page.getByText("GitHub 已连接，发布目标已保存。")).toBeVisible()
  await expect(button("检测连接")).toBeVisible()
  await page.screenshot({path:"test-results/views/connections.png"})
  await button("全部插件").click()
  await button("Cloudflare").click()
  await button("连接 Cloudflare").click()
  await expect(page.getByText("AB12-CD34")).toBeVisible()
  await expect.poll(()=>page.evaluate(()=>sessionStorage.getItem("opened"))).toBe(cloudUrl)
  cloudApproved=true
  await expect(button("发布账号")).toBeVisible()
  await expect(button("确认绑定")).toBeDisabled()
  await button("发布账号").click()
  await page.getByRole("option",{name:"Studio"}).click()
  expect(cloudSaved).toBe(false)
  await button("确认绑定").click()
  await expect(page.getByText("studio.workers.dev",{exact:true})).toBeVisible()
  await expect(button("检测连接")).toHaveCount(1)
  await button("全部插件").click()
  await button("只看已连接").click()
  await expect(button("GitHub")).toBeVisible()
  await expect(button("Cloudflare")).toBeVisible()
  await expect(button("Gmail")).toHaveCount(0)
  await page.screenshot({path:"test-results/views/connections-bound.png"})
})
