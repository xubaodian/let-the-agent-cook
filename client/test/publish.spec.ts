import {test, expect} from "@playwright/test"

test("Publishing requires explicit review and keeps the PR separate from a live URL", async({page})=>{
  const grants: unknown[]=[]
  const responses:Record<string, unknown>={
    models:{chat:{default:"m",available:["m"]},image:{available:[]}},
    capabilities:{workspace:true,sandbox:"native"},projects:[],
    sessions:[{id:"s",name:"小游戏交付",project_id:null}],
    "sessions/s":[{run_id:"r",model:"m",task:"生成游戏",status:"succeeded",text:"完成",
      artifacts:[{id:"a",path:"r-artifacts/b/story.publish.zip",media_type:"application/zip"}]}],
    "publications/settings":{account:"demo",repo:"owner/site",cloud:true,gallery:true,editable:false},
    "publications/preview":{slug:"story",kind:"game",title:"互动故事",summary:"选择自己的结局",ticket:"preview",
      revision:"rev",current:null,versions:[],files:[{name:"index.html",bytes:90}],cover:"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="},
    "publications/preview/confirm":{url:"https://story.example.workers.dev/",status:"pending",pr:"https://github.com/owner/site/pull/1"}
  }
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    if(path==="runs/r/events")return route.fulfill({contentType:"text/event-stream",body:""})
    if(path.endsWith("/confirm"))grants.push(req.postDataJSON())
    return route.fulfill({json:responses[path]??{}})
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  await page.getByText("连接工作区").click()
  await page.getByRole("button",{name:"小游戏交付",exact:true}).click()
  const open=page.getByRole("button",{name:"发布 story.publish.zip"})
  for(const submit of [false,true]){
    await open.click()
    await page.getByText("检查发布内容").click()
    await expect(page.getByText("互动故事")).toBeVisible()
    await expect(page.getByLabel(/收录到作品展/)).not.toBeChecked()
    expect(grants).toEqual([])
    if(!submit){await page.keyboard.press("Escape");continue}
    await page.getByLabel(/收录到作品展/).check()
    await page.screenshot({path:"test-results/views/publish.png"})
    await page.getByText("确认公开发布").click()
    await expect(page.getByText(/等待合并/)).toBeVisible()
    expect(grants).toEqual([{revision:"rev",listing:true,original:false,remove:false}])
  }
})
