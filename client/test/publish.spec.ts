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
    await page.getByText("确认公开发布并收录").click()
    await expect(page.getByRole("dialog").getByText(/等待合并/)).toBeVisible()
    expect(grants).toEqual([{revision:"rev",listing:true,original:false,remove:false}])
  }
})

test("a new chat request opens review and a later listing never republishes",async({page})=>{
  const confirmations:unknown[]=[]
  let turns=0
  const url="https://demo.test.workers.dev/"
  await page.route("**/v1/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.slice(4)
    const json=(value:unknown)=>route.fulfill({json:value})
    if(path==="sessions"&&req.method()==="POST")return json({id:"s"})
    if(path==="runs")return json({run_id:"r"+(++turns)})
    if(path.endsWith("/events"))return route.fulfill({contentType:"text/event-stream",body:""})
    if(path==="sessions/s")return json(Array.from({length:turns},(_,i)=>({
      run_id:"r"+(i+1),task:i?"把刚才的游戏收录到作品展":"只发独立网址",status:"succeeded",model:"m",
      artifacts:i?[]:[{id:"a",path:"r1-artifacts/b/demo.publish.zip",media_type:"application/zip"}],
      publication:{action:i?"gallery":"publish",title:"云间漫步",slug:"demo",existing:!!i}
    })))
    if(path==="publications/preview"){
      expect(req.postDataJSON()).toEqual({run:"r"+turns,from_chat:true})
      return json({title:"云间漫步",slug:"demo",kind:"game",existing:turns===2,revision:"v1",ticket:"t"+turns,
        account:"cloud",repo:"owner/site",versions:[],files:[{name:"index.html",bytes:500}],
        current:turns===2?"v1":null,url:turns===2?url:null,summary:"键盘控制移动",
        cover:"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="})
    }
    if(path.endsWith("/confirm")){
      confirmations.push(req.postDataJSON())
      return json(turns===1?{url,revision:"v1",status:"published"}:
        {url,revision:"v1",status:"pending",automatic:true,pr:"https://github.com/owner/site/pull/12"})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"m",available:["m"]},image:{available:[]}},
      capabilities:{workspace:true,sandbox:"native"},projects:[],sessions:turns?[{id:"s",name:"发布对话",project_id:null}]:[],
      "publications/settings":{cloud:true,gallery:true,account:"cloud",repo:"owner/site",editable:false}
    }
    return json(data[path]??[])
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  await page.getByText("连接工作区").click()
  const send=async (message:string)=>{
    await page.locator(".input textarea").fill(message)
    await page.getByLabel("发送").click()
  }
  await send("只发独立网址")
  const dialog=page.getByRole("dialog")
  await expect(dialog.getByLabel(/收录到作品展/)).not.toBeChecked()
  await page.keyboard.press("Escape")
  expect(confirmations).toHaveLength(0)
  await page.getByRole("button",{name:"检查发布",exact:true}).click()
  await dialog.getByRole("button",{name:"确认公开发布",exact:true}).click()
  await dialog.getByRole("button",{name:"完成"}).click()
  await expect(page.locator(".publication-card a").first()).toHaveAttribute("href",url)
  expect(confirmations).toEqual([{revision:"v1",listing:false,original:false,remove:false}])
  await send("把刚才的游戏收录到作品展")
  await expect(dialog.getByText(/仅收录已验证/)).toBeVisible()
  await expect(dialog.getByText(/owner\/site/)).toBeVisible()
  expect(confirmations).toHaveLength(1)
  await page.screenshot({path:"test-results/views/chat-listing.png"})
  await dialog.getByRole("button",{name:"确认收录到作品展"}).click()
  await expect(dialog.getByText(/CI 通过后自动合并/)).toBeVisible()
  expect(confirmations[1]).toEqual({revision:"v1",listing:true,original:false,remove:false})
})
