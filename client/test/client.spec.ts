import {readFile} from "node:fs/promises"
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
      const events=[
        {type:"model.started",data:{turn:1}},
        {type:"message.delta",data:{text:"查找",turn:1}},
        {type:"message.delta",data:{text:"资料",turn:1}},
        {type:"tool.started",data:{name:"web_search",tool_call_id:"1"}},
        {type:"tool.finished",data:{name:"web_search",tool_call_id:"1",is_error:true}},
        {type:"run.steering",data:{text:"请加上数据来源"}},
        {type:"model.started",data:{turn:2}},
        {type:"message.delta",data:{text:"整理来源",turn:2}},
        {type:"tool.started",data:{name:"submit_results",tool_call_id:"2"}},
        {type:"tool.finished",data:{name:"submit_results",tool_call_id:"2",is_error:false}},
        {type:"ui.attached",data:{attachment:{kind:"artifacts",data:{ids:["private-id"]}}}},
        {type:"model.started",data:{turn:3}},
        {type:"message.delta",data:{text:"冗长总结",turn:3}}
      ]
      return route.fulfill({contentType:"text/event-stream",
        body:events.map((e,i)=>"data: "+JSON.stringify({...e,seq:i+1})+"\n\n").join("")})
    }
    if(path==="runs/r/artifacts/a")return route.fulfill({contentType:"text/markdown",body:"# 这是预览"})
    if(path==="runs/r/artifacts/b")return route.fulfill({body:"original-pptx"})
    const response:Record<string,unknown>={
      personal:{goals:[],rules:[],items:[],drafts:[],connections:{google:false,github:false,recipients:[],oauth:false}},
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},
      capabilities:{workspace:true,sandbox:"native"},projects:[],
      sessions:created?[{id:"s",name:"摘要",project_id:null}]:[],
      "sessions/s":[{run_id:"r",model:"test",task:"写一份摘要",status:done?"succeeded":"running",
        text:done?"**已交付**":"",artifacts:done?[
          {id:"a",path:"r-artifacts/b/notes.md"},{id:"b",path:"r-artifacts/b/年度总结.pptx"}]:[]}]
    }
    return route.fulfill({json:response[path]??[]})
  })
  await page.goto("/")
  await page.getByLabel("服务令牌").fill("demo")
  await page.getByText("连接工作区").click()
  await page.getByText("定时任务",{exact:true}).click()
  await page.getByText("新建定时任务").click()
  await expect(page.getByLabel("频率")).toHaveValue("weekdays")
  const schedule=page.locator(".schedule")
  await expect(schedule.locator("input[type=checkbox]")).toHaveCSS("accent-color","rgb(18, 107, 86)")
  await expect(schedule.locator(".solid")).toHaveCSS("background-color","rgb(18, 107, 86)")
  await expect(page.locator("dialog")).toHaveCSS("outline-style","none")
  for(const field of ["频率","运行时间","时区"])await expect(page.getByLabel(field)).toHaveCSS("height","40px")
  await page.screenshot({path:"test-results/views/schedule.png"})
  await page.getByLabel("频率").selectOption("weekly")
  await expect(page.getByLabel("星期")).toBeVisible()
  await page.getByLabel("频率").selectOption("once")
  await expect(page.getByLabel("日期")).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByText("个人助理",{exact:true}).click()
  await page.getByText("连接应用",{exact:true}).click()
  await expect(page.getByRole("button",{name:"GitHub",exact:true})).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.locator(".input textarea").fill("写一份摘要")
  await page.getByLabel("发送").click()
  await expect(page.locator(".delivery")).toHaveCount(2)
  const trace=page.getByRole("button",{name:/执行记录.*2 次工具调用/})
  await expect(trace).toHaveAttribute("aria-expanded","false")
  await expect(trace).toContainText("1 次失败")
  await expect(page.getByText("请加上数据来源")).toBeVisible()
  await expect(page.locator("article .step")).toHaveCount(0)
  await trace.click()
  await expect(page.locator("article .step")).toHaveCount(2)
  await expect(page.locator("article")).toContainText("查找资料搜索网页 · 失败请加上数据来源第 2 轮整理来源提交成果")
  await expect(page.locator("article")).not.toContainText(/已交付|冗长总结|artifacts|private-id/)
  await expect(page.locator(".delivery .orange")).toHaveCount(1)
  await expect(page.locator(".delivery .slate")).toHaveCount(1)
  await page.screenshot({path:"test-results/views/results.png"})
  const started=page.waitForEvent("download")
  await page.getByRole("button",{name:"下载 年度总结.pptx"}).click()
  const download=await started
  expect(download.suggestedFilename()).toBe("年度总结.pptx")
  expect(await readFile(await download.path(),"utf8")).toBe("original-pptx")
  await expect(page.locator(".preview")).toHaveCount(0)
  await page.getByRole("button",{name:"预览 notes.md"}).click()
  await expect(page.locator(".sheet h1")).toHaveText("这是预览")
  await page.getByText("引用此版本").click()
  await expect(page.locator(".input textarea")).toHaveValue(/@notes.md/)
  await page.setViewportSize({width:390,height:800})
  await page.getByTitle("关闭预览").click()
  expect(await page.evaluate(()=>document.body.scrollWidth)).toBeLessThanOrEqual(390)
  expect(errors).toEqual([])
})

test("desktop model menus search independently and recover without erasing a selection",async({page})=>{
  await page.addInitScript(()=>{
    let firstImage=true
    window.cook={onLost:()=>()=>{},call:async(input:unknown)=>{
      const {action,kind,openrouter}=input as Record<string,string>
      if(action==="status")return {runtime:"开发环境",sources:{},chat:"saved/chat",chats:["saved/chat"],image:"",images:[],turns:300}
      if(action==="models"){
        if(openrouter!=="fixture")throw Error("未收到输入的密钥")
        if(kind==="chat")return {chats:["example/alpha","example/beta"]}
        if(firstImage){firstImage=false;throw Error("OpenRouter 请求超时")}
        return {images:["example/image"]}
      }
      return {}
    }}
  })
  await page.goto("/")
  await page.getByLabel("OpenRouter API Key").fill("fixture")
  await page.getByText("获取可选模型",{exact:true}).click()
  await page.getByRole("option",{name:"example/beta"}).waitFor()
  const search=page.getByRole("combobox",{name:"搜索对话模型"})
  await search.fill("BETA")
  await expect(page.getByRole("option")).toHaveCount(1)
  await search.press("Enter")
  await expect(page.locator("#chat-id")).toHaveValue("example/beta")
  await page.getByText("获取可选图像模型",{exact:true}).click()
  await expect(page.getByRole("alert")).toContainText("超时")
  await page.getByRole("button",{name:/重试.*图像/}).click()
  await page.getByRole("option",{name:"example/image"}).click()
  await expect(page.locator("#image-id")).toHaveValue("example/image")
  await expect(page.locator("#chat-id")).toHaveValue("example/beta")
  await expect(page.getByRole("alert")).toHaveCount(0)
  await page.screenshot({path:"test-results/views/models.png"})
  await page.locator("#image-id").fill("custom/manual")
  await expect(page.locator("#image-id")).toHaveValue("custom/manual")
})

test("collapse active calls independently while errors and final answers stay visible",async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem("cook.token","demo"))
  await page.route("**/v1/**",route=>{
    const path=new URL(route.request().url()).pathname.slice(4)
    if(path.endsWith("/events")){
      const failed=path==="runs/bad/events", plain=path==="runs/plain/events"
      const events=plain?[{type:"message.delta",data:{text:"已收到",turn:1}}]:[
        {type:"model.started",data:{turn:1}},
        {type:"tool.started",data:{name:"read_connector",tool_call_id:"1"}},
        {type:"tool.finished",data:{name:"read_connector",tool_call_id:"1",is_error:failed}},
        ...(failed?[]:[{type:"model.started",data:{turn:2}},
          {type:"tool.started",data:{name:"read_file",tool_call_id:"2"}}])
      ]
      return route.fulfill({contentType:"text/event-stream",
        body:events.map((e,i)=>"data: "+JSON.stringify({...e,seq:i+1})+"\n\n").join("")})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},capabilities:{workspace:true},
      sessions:[{id:"s",name:"项目问答",project_id:null}],
      "sessions/s":[
        {run_id:"plain",model:"test",task:"你好",status:"succeeded",text:"已收到",artifacts:[]},
        {run_id:"bad",model:"test",task:"查询日历",status:"failed",error:"需要重新授权",artifacts:[]},
        {run_id:"live",model:"test",task:"整理周报",status:"running",artifacts:[]}
      ]
    }
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  await page.getByText("项目问答").click()
  const live=page.getByRole("button",{name:/正在处理.*第 2 轮.*2 次工具调用/})
  const failed=page.getByRole("button",{name:/执行记录.*1 次失败/})
  await expect(live).toHaveAttribute("aria-expanded","true")
  await expect(failed).toHaveAttribute("aria-expanded","true")
  await expect(page.locator("article").first().getByRole("button",{name:/执行记录/})).toHaveCount(0)
  await live.click()
  await expect(live).toHaveAttribute("aria-expanded","false")
  await expect(page.locator(".step")).toHaveCount(1)
  await expect(page.locator(".step")).toContainText("读取已连接应用 · 失败")
  await failed.click()
  await expect(page.locator(".step")).toHaveCount(0)
  await expect(page.getByText("需要重新授权")).toBeVisible()
  await expect(page.getByText("已收到",{exact:true})).toBeVisible()
})

test("a completed conversation replays all turns and keeps its text-only answer once",async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem("cook.token","demo"))
  await page.route("**/v1/**",route=>{
    const path=new URL(route.request().url()).pathname.slice(4)
    if(path==="runs/r/events"){
      const events=[]
      for(let n=1;n<=91;n++){
        events.push({type:"model.started",data:{turn:n}},
          {type:"tool.started",data:{name:"read_file",tool_call_id:String(n)}},
          {type:"tool.finished",data:{name:"read_file",tool_call_id:String(n)}})
      }
      events.push({type:"model.started",data:{turn:92}},{type:"message.delta",data:{text:"正常回答"}})
      return route.fulfill({contentType:"text/event-stream",body:events.map((e,i)=>"data: "+JSON.stringify({...e,seq:i+1})+"\n\n").join("")})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},capabilities:{workspace:true},
      sessions:[{id:"s",name:"历史会话",project_id:null}],
      "sessions/s":[{run_id:"r",model:"test",task:"查看文档",status:"succeeded",text:"**正常回答**",artifacts:[]}]
    }
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  await page.getByText("历史会话").click()
  const trace=page.getByRole("button",{name:/执行记录.*91 轮.*91 次工具调用/})
  await expect(trace).toHaveAttribute("aria-expanded","false")
  await expect(page.locator(".step")).toHaveCount(0)
  await expect(page.getByText("正常回答",{exact:true})).toBeVisible()
  await page.screenshot({path:"test-results/views/trace-closed.png"})
  await trace.press("Enter")
  await expect(trace).toHaveAttribute("aria-expanded","true")
  await expect(page.locator(".step")).toHaveCount(91)
  await expect(page.locator(".step").first()).toBeVisible()
  await expect(page.locator(".step").last()).toContainText("第 91 轮")
  await page.screenshot({path:"test-results/views/trace-open.png"})
  await trace.press("Space")
  await expect(trace).toHaveAttribute("aria-expanded","false")
  await expect(page.locator(".step")).toHaveCount(0)
  await expect(page.getByText("正常回答",{exact:true})).toHaveCount(1)
})

test("streaming preserves rounds across batches, retries and nested tool IDs",async()=>{
  const {append,timeline}=await import("../src/timeline")
  type Entry=import("../src/api").Log
  let seq=0
  const event=(type:string,data:Entry["data"],child=false):Entry=>({
    seq:++seq,type,data,timestamp:"",run_id:child?"child":"root",parent_run_id:child?"root":undefined
  })
  const start=event("model.started",{turn:1})
  const delta=event("message.delta",{turn:1,text:"正在整理"})
  let history=append([],[start,delta])
  expect(timeline(history).answer).toBe("正在整理")
  const parent={name:"delegate",tool_call_id:"shared"}
  const child={name:"submit_results",tool_call_id:"shared"}
  history=append(history,[delta,event("tool.started",parent),event("tool.started",child,true),
    event("message.delta",{text:"子任务内部文本"},true),event("tool.finished",child,true)])
  const progress=timeline(history)
  expect(progress.submitted).toBe(false)
  expect(progress.rows[0].text).toBe("正在整理")
  expect(progress.rows[0].tools.map(t=>t.state)).toEqual(["running","done"])
  const submit={name:"submit_results",tool_call_id:"final"}
  history=append(history,[event("tool.finished",parent),event("model.started",{turn:2}),
    event("tool.started",submit),event("tool.finished",submit),event("model.started",{turn:3})])
  expect(timeline(history)).toMatchObject({current:3,submitted:true,count:3})
  expect(timeline(append(history,[event("run.submission_required",{})])).submitted).toBe(false)
})

test("continue an interrupted session from the normal composer without a resume button",async({page})=>{
  const sent:Record<string,unknown>[]=[]
  const recovery={source:"failed",rounds:28,files:3,partial:false}
  await page.addInitScript(()=>sessionStorage.setItem("cook.token","demo"))
  await page.route("**/v1/**",route=>{
    const req=route.request(), path=new URL(req.url()).pathname.slice(4)
    if(path==="runs"&&req.method()==="POST"){
      sent.push(req.postDataJSON())
      return route.fulfill({json:{run_id:"next"}})
    }
    if(path.endsWith("/events"))return route.fulfill({contentType:"text/event-stream",body:""})
    const responses:Record<string,unknown>={
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},capabilities:{workspace:true},
      sessions:[{id:"s",name:"离线场景",project_id:null}],
      "sessions/s":[{run_id:"failed",model:"test",task:"制作场景",status:"failed",
        artifacts:[{id:"a",path:"failed-artifacts/batch/scene.html",media_type:"text/html"}],
        error:"连接中断",...(!sent.length&&{recovery})},
        ...(sent.length?[{run_id:"next",task:"继续",model:"test",status:"succeeded",artifacts:[],
          text:"完成",restored:recovery}]:[])]
    }
    return route.fulfill({json:responses[path]??[]})
  })
  await page.goto("/")
  await page.getByText("离线场景",{exact:true}).click()
  await expect(page.getByText("连接中断",{exact:true})).toBeVisible()
  await expect(page.getByRole("button",{name:"下载 scene.html"})).toBeVisible()
  await expect(page.locator(".delivery").getByRole("button",{name:/发布/})).toHaveCount(0)
  await expect(page.getByRole("button",{name:/继续执行|继续协作|带上补充继续/})).toHaveCount(0)
  expect(sent).toHaveLength(0)
  const composer=page.locator(".input textarea")
  await expect(composer).toHaveAttribute("placeholder",/继续/)
  await composer.fill("继续")
  await composer.press("Enter")
  await expect(page.getByRole("status").filter({hasText:"已恢复上次任务"})).toContainText("已完成 28 轮")
  expect(sent).toHaveLength(1)
  expect(sent[0]).toMatchObject({session_id:"s",task:"继续",resume_from:"failed",model:"test"})
})

test("switching live sessions keeps the right trace, resumes by raw cursor and recovers after an early EOF",async({page})=>{
  const errors:string[]=[], reads:{[id:string]:number[]}={a:[],b:[]}
  page.on("pageerror",e=>errors.push(e.message))
  await page.addInitScript(()=>sessionStorage.setItem("cook.token","fixture"))
  let failed=false, done=false, hold=false
  let release!:()=>void
  const delayed=new Promise<void>(resolve=>{release=resolve})
  await page.route("**/v1/**",async route=>{
    const req=route.request(), path=new URL(req.url()).pathname.slice(4)
    const id=path.split("/")[1]
    if(path.startsWith("sessions/")){
      if(hold&&id==="a")await delayed
      if(failed&&id==="b")return route.fulfill({status:503,json:{}})
      return route.fulfill({json:[{run_id:id,model:"gpt-test",task:"任务 "+id,
        status:done&&id==="a"?"succeeded":"running",text:done?"最终答复":"",artifacts:[]}]})
    }
    if(path.endsWith("/events")){
      const cursor=Number(req.headers()["last-event-id"])
      reads[id].push(cursor)
      const first=[
        {seq:1,type:"run.started",data:{}},
        {seq:2,type:"model.started",data:{turn:1}},
        {seq:3,type:"message.delta",data:{text:"进度-"+id,turn:1}},
        {seq:4,type:"run.completed",parent_run_id:id,data:{}},
        {seq:5,type:id==="b"?"run.paused":"run.resumed",data:{}},
      ]
      const events=cursor===0?first:id==="a"&&done?[
        first[2],{seq:6,type:"message.delta",data:{text:"已补齐",turn:1}},
        {seq:7,type:"run.completed",data:{}}
      ]:[]
      return route.fulfill({contentType:"text/event-stream",body:events.map(e=>"data: "+JSON.stringify(e)+"\n\n").join("")})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"gpt-test",available:["gpt-test"]},image:{available:[]}},capabilities:{workspace:true},
      sessions:["a","b"].map(id=>({id,name:"会话 "+id,project_id:null}))
    }
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  const select=(id:string)=>page.getByRole("button",{name:"会话 "+id,exact:true}).click()
  const article=page.locator("article")
  await select("a")
  await expect(article).toContainText("进度-a")
  // A clean EOF without a root terminal must reconnect while we stay on the same page.
  await expect.poll(()=>reads.a).toContain(5)
  await select("b")
  await expect(article).toContainText("进度-b")
  await expect(page.locator(".composer")).toContainText("已暂停")
  hold=true
  await select("a")
  await expect(article).toContainText("进度-a")
  await expect(article).not.toContainText("进度-b")
  await expect(page.locator(".composer")).not.toContainText("已暂停")
  for(let n=0;n<6;n++){
    await select("b")
    await expect(article).toContainText("进度-b")
    await select("a")
    await expect(article).toContainText("进度-a")
  }
  failed=true
  await select("b")
  await expect(page.getByRole("button",{name:"重新加载"})).toBeVisible()
  await expect(article).toContainText("进度-b")
  hold=false
  release()
  failed=false
  await page.getByRole("button",{name:"重新加载"}).click()
  await expect(page.getByRole("button",{name:"重新加载"})).toHaveCount(0)
  await expect(article).toContainText("进度-b")
  done=true
  await select("a")
  await expect(article).toContainText("最终答复")
  await expect(page.locator(".composer")).not.toContainText("任务进行中")
  for(const cursors of Object.values(reads)){
    expect(cursors.filter(n=>n===0)).toHaveLength(1)
    expect(cursors.slice(1).every(n=>n===5||n===7)).toBeTruthy()
  }
  expect(errors).toEqual([])
})

test("a cold session has a loading indicator and failed reads can be retried",async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem("cook.token","demo"))
  let release!:()=>void
  const stalled=new Promise<void>(resolve=>{release=resolve})
  let tries=0
  await page.route("**/v1/**",async route=>{
    const path=new URL(route.request().url()).pathname.slice(4)
    if(path==="sessions/c"&&tries++===0){
      await stalled
      return route.fulfill({status:503,json:{}})
    }
    const data:Record<string,unknown>={
      models:{chat:{default:"test",available:["test"]},image:{available:[]}},capabilities:{workspace:true},
      sessions:[{id:"c",name:"未加载",project_id:null}],
      "sessions/c":[{run_id:"c",model:"test",task:"正在排队",status:"queued",artifacts:[]}]
    }
    if(path.endsWith("/events"))return route.fulfill({contentType:"text/event-stream",body:": heartbeat\n\n"})
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  await page.getByText("未加载",{exact:true}).click()
  await expect(page.getByText("正在加载会话…")).toBeVisible()
  await page.locator(".input textarea").fill("先不要发送")
  await expect(page.getByLabel("发送",{exact:true})).toBeDisabled()
  release()
  await page.getByRole("button",{name:"重新加载"}).click()
  await expect(page.locator("article")).toContainText("排队中")
  await expect(page.getByRole("button",{name:"暂停",exact:true})).toHaveCount(0)
  await expect(page.getByRole("button",{name:"停止",exact:true})).toBeVisible()
})
