import {expect,test,type Page} from "@playwright/test"

const catalog:import("../src/api").Models={
  chat:{default:"alpha/chat",available:["alpha/chat","beta/chat"]},
  image:{default:null,available:["art/image","studio/image"]}
}
const button=(page:Page,name:string)=>page.getByRole("button",{name,exact:true})
const shot=(page:Page,name:string)=>page.screenshot({path:"test-results/views/"+name+".png"})

async function workspace(page:Page,desktop=false,models=catalog){
  if(!desktop)await page.addInitScript(()=>sessionStorage.setItem("cook.token","demo"))
  const writes:{path:string;body:any}[]=[]
  const selection={skills:[] as string[],plugins:[] as string[],mcp_tools:[] as string[]}
  const data={
    local:true,scope:"global",selection,initial:selection,skills:["analysis"],
    plugins:[{name:"studio",description:"生成报告",skills:["analysis"],provided:[],agents:[],hooks:1}],
    servers:[{name:"sales",plugin:"studio",target:"https://example.com/mcp",type:"streamable-http",tools:[] as string[],revision:"rev"}],
    packages:[] as {name:string;source:string;kind:string;id:string}[]
  }
  const memory={enabled:false,failed:0,pending:[],notes:[
    {id:"a",text:"报告先写结论",project_id:"p",kind:"preference",version:1,origin:"user",archived:0,evidence:"[]",pinned:1},
    {id:"b",text:"每周三开会",project_id:null,kind:"fact",version:2,origin:"user",archived:0,evidence:"[]",pinned:0}
  ]}
  await page.route("**/v1/**",route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname.slice(4)
    if(req.method()!=="GET"){
      const body=req.postDataJSON()
      writes.push({path,body})
      if(path==="extensions/test")return route.fulfill({json:{tools:["read_data","export_data"]}})
      if(path==="extensions/install"){
        data.packages.push({name:"demo",kind:"mcp",source:"本机",id:"svc"})
        data.servers.push({name:"demo",plugin:"",target:"node sample.js",type:"stdio",tools:[],revision:"r2"})
      }
      if(path==="extensions")data.selection=body
      if(path==="sessions")return route.fulfill({json:{id:"s"}})
      if(path==="projects")return route.fulfill({json:{id:"p"}})
    }
    const responses:Record<string,unknown>={
      models,capabilities:{image_opt_out:true,planning:true,memory:true,projects:true,workflows:true,extensions:true,workspace:true,sandbox:"native"},
      projects:[{id:"p",name:"销售分析",archived:0,instructions:""}],
      "projects/p/home":{tasks:[],goals:[],inputs:[],deliveries:[],config:{model:"",paths:[],file_ids:[]},schedules:[]},
      extensions:data,"skills/versions":{},memory
    }
    return route.fulfill({json:responses[path]??[]})
  })
  await page.goto("/")
  return writes
}

test("first launch saves both model lists, then guides the user to an editable task",async({page})=>{
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      const args=input as Record<string,unknown>
      if(args.action==="save")sessionStorage.setItem("edits",JSON.stringify(args.modelChanges))
      return {runtime:"开发环境",office:true,sources:{openrouter:"OPENROUTER_API_KEY"},chat:"",chats:["old/model"],
        image:"",images:[],turns:300}
    }}
  })
  const writes=await workspace(page,true)
  await page.locator("#chat-id").fill("alpha/chat")
  await button(page,"加入列表").click()
  await button(page,"移除 old/model").click()
  await page.locator("#image-id").fill("art/image")
  await button(page,"加入列表").click()
  await button(page,"清除默认").click()
  for(const [width,height] of [[960,600],[520,640],[1280,720]]){
    await page.setViewportSize({width,height})
    await expect(button(page,"进入工作台")).toBeInViewport({ratio:1})
    await expect(page.getByLabel("进入后开启新手引导")).toBeInViewport({ratio:1})
  }
  await button(page,"进入工作台").click()
  await expect(page.getByText("想先试试什么？")).toBeVisible()
  expect(await page.evaluate(()=>JSON.parse(sessionStorage.getItem("edits")!))).toEqual({
    chat:{add:["alpha/chat"],remove:["old/model"]},image:{add:["art/image"],remove:[]}})
  await shot(page,"guide")
  await page.getByText("发起第一次对话").click()
  await page.getByLabel("任务草稿").fill("整理会议记录")
  await button(page,"放入输入框").click()
  await expect(page.locator(".input textarea")).toHaveValue("整理会议记录")
  await button(page,"对话模型").click()
  await page.getByLabel("搜索对话模型").fill("BETA")
  await page.getByLabel("搜索对话模型").press("Enter")
  await expect(button(page,"图像模型")).toHaveCount(0)
  await button(page,"对话模型").click()
  await button(page,"本次任务设置").click()
  await button(page,"图像模型").press("ArrowDown")
  await page.getByRole("option",{name:"art/image"}).click()
  await page.getByTitle("关闭",{exact:true}).click()
  expect(writes).toHaveLength(0)
  await shot(page,"composer")
  await button(page,"发送").click()
  await expect.poll(()=>writes.find(r=>r.path==="runs")?.body).toMatchObject({model:"beta/chat",image_model:"art/image"})
})

test("reasoning defaults, supported choices, model switching and a per-turn override",async({page})=>{
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      const args=input as Record<string,unknown>
      if(args.action==="models"&&args.includeReasoning)return {
        chats:["alpha/chat","beta/chat"],supportedEfforts:{"alpha/chat":["low","medium","high","xhigh"],"beta/chat":[]}}
      return {runtime:"开发环境",office:true,sources:{openrouter:"configured"},chat:"alpha/chat",
        chatEfforts:{"alpha/chat":"medium"},chats:["alpha/chat","beta/chat"],images:[],image:"",turns:300}
    }}
  })
  const writes=await workspace(page,true)
  const picker=button(page,"推理档位")
  await expect(picker).toHaveText("中")
  await picker.click()
  const slider=page.getByRole("slider",{name:"推理强度"})
  await expect(slider).toHaveValue("1")
  await slider.press("End")
  await expect(picker).toHaveText("极高")
  await page.keyboard.press("Escape")
  await button(page,"对话模型").click()
  await page.getByRole("option",{name:"beta/chat"}).click()
  await expect(picker).toBeDisabled()
  await expect(picker).toHaveText("默认")
  await button(page,"对话模型").click()
  await page.getByRole("option",{name:"alpha/chat"}).click()
  await expect(picker).toHaveText("中")
  await picker.click()
  await button(page,"high").click()
  await page.keyboard.press("Escape")
  await page.locator(".input textarea").fill("做一个小游戏")
  await shot(page,"reasoning")
  await button(page,"发送").click()
  await expect.poll(()=>writes.find(r=>r.path==="runs")?.body).toMatchObject({model:"alpha/chat",reasoning_effort:"high"})
})

test("two hub tabs and custom cards keep installation, connection and grants separate",async({page})=>{
  const writes=await workspace(page)
  await button(page,"插件").click()
  await expect(page.getByRole("group",{name:"插件分类"}).getByRole("button")).toHaveText(["插件","技能"])
  await expect(page.getByText(/studio|Plugins ·|MCP ·/)).toHaveCount(0)
  await button(page,"技能").click()
  await page.getByLabel("analysis",{exact:true}).check()
  await button(page,"保存选择").click()
  await expect(page.getByText("已保存，下一次任务生效。")).toBeVisible()
  await button(page,"添加").click()
  await button(page,"添加 MCP 服务").click()
  await page.getByLabel("服务名称").fill("demo")
  await page.getByLabel("服务地址").fill("https://example.com/mcp")
  await button(page,"添加插件").click()
  await expect(button(page,"demo · 自定义插件")).toBeVisible()
  await shot(page,"plugin-hub")
  await page.getByLabel("搜索插件").fill("demo")
  await expect(button(page,"Gmail")).toHaveCount(0)
  await button(page,"demo · 自定义插件").click()
  await button(page,"测试连接并发现工具").click()
  expect(writes.map(w=>w.path)).toEqual(["extensions","extensions/install"])
  await button(page,"信任并连接").click()
  await expect(page.getByLabel("read_data")).not.toBeChecked()
  expect(writes[2]).toEqual({path:"extensions/test",body:{name:"demo",revision:"r2",confirmed:true}})
  await page.getByLabel("read_data").check()
  await shot(page,"extensions")
  await button(page,"保存选择").click()
  await expect.poll(()=>writes[3]?.body).toEqual({skills:["analysis"],plugins:[],mcp_tools:["demo/read_data"]})
  await expect(page.getByText("已保存，下一次任务生效。")).toBeVisible()
  await button(page,"全部插件").click()
  await button(page,"只看已连接").click()
  await expect(button(page,"demo · 自定义插件")).toContainText("已授权 1 个工具")
})

test("stdio arguments preserve spaces, import focuses the server and does not run it",async({page})=>{
  const writes=await workspace(page)
  await page.getByTitle("新手引导").click()
  await page.getByText("接入 MCP",{exact:true}).click()
  await button(page,"添加 MCP").click()
  await page.getByLabel("服务名称").fill("demo")
  await button(page,"本机命令 · stdio").click()
  await page.getByLabel("启动命令").fill("node")
  await page.getByLabel("参数 1",{exact:true}).fill("/folder with space/sample.js")
  await button(page,"添加插件").click()
  await expect(page.getByText(/刚导入/)).toBeVisible()
  expect(writes).toEqual([{path:"extensions/install",body:{mcpServers:{
    demo:{type:"stdio",command:"node",args:["/folder with space/sample.js"]}}}}])
  await expect(button(page,"保存选择")).toBeDisabled()
})

test("memory center filters by project and type, supports escape and confirms deletion",async({page})=>{
  const writes=await workspace(page)
  await button(page,"记忆中心").click()
  await expect(page.getByText("每周三开会")).toBeVisible()
  await button(page,"按项目筛选").click()
  await page.getByLabel("搜索项目").press("Escape")
  await expect(page.locator("dialog")).toBeVisible()
  await button(page,"按项目筛选").click()
  await page.getByRole("option",{name:"销售分析"}).click()
  await expect(page.getByText("每周三开会")).toHaveCount(0)
  await page.getByLabel("按类型筛选").selectOption("fact")
  await expect(page.getByText("没有符合条件的记忆。")).toBeVisible()
  await button(page,"重置筛选").click()
  await page.getByLabel("搜索记忆").fill("结论")
  await expect(page.getByText("报告先写结论")).toBeVisible()
  await shot(page,"memory")
  await button(page,"删除记忆").click()
  await button(page,"取消").click()
  expect(writes).toHaveLength(0)
  await page.setViewportSize({width:390,height:800})
  const fits=await page.locator("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)
  expect(fits).toBeTruthy()
})

test("guided schedule starts disabled and project settings target that project",async({page})=>{
  const writes=await workspace(page)
  await page.getByTitle("新手引导").click()
  await page.getByText("创建定时任务",{exact:true}).click()
  await expect(page.getByLabel("启用计划")).not.toBeChecked()
  await button(page,"选择其他功能").click()
  await page.getByText("创建项目",{exact:true}).click()
  await page.getByLabel("项目名称").fill("销售分析")
  expect(writes).toHaveLength(0)
  await button(page,"创建并打开项目").click()
  await button(page,"设置").click()
  await button(page,"项目扩展").click()
  await expect(page.getByLabel("配置范围")).toHaveValue("project")
  expect(writes[0].body.name).toBe("销售分析")
})

test("guided memory only writes to the explicitly selected project after save",async({page})=>{
  const writes=await workspace(page)
  await page.getByTitle("新手引导").click()
  await page.getByText("添加记忆",{exact:true}).click()
  await page.getByLabel("偏好或背景").fill("分析时优先参考本周数据")
  await button(page,"记忆范围").click()
  await page.getByRole("option",{name:"销售分析"}).click()
  expect(writes).toHaveLength(0)
  const request=page.waitForRequest(req=>req.method()==="PUT"&&new URL(req.url()).pathname==="/v1/memory")
  await button(page,"保存记忆").click()
  expect(new URL((await request).url()).searchParams.get("project")).toBe("p")
  await expect.poll(()=>writes[0]?.body).toMatchObject({kind:"preference",text:"分析时优先参考本周数据"})
  await expect(page.getByText("保存成功")).toBeVisible()
  await button(page,"完成引导").click()
  await expect(page.locator("dialog")).toHaveCount(0)
})

test("invalid MCP input is recoverable, with no raw credentials in errors",async({page})=>{
  const writes=await workspace(page)
  await button(page,"插件").click()
  await button(page,"添加").click()
  await button(page,"添加 MCP 服务").click()
  await page.getByLabel("添加方式").selectOption("json")
  await page.getByLabel("mcpServers 配置").fill('{"mcpServers":{"demo":{"headers":"fixture-only"')
  await button(page,"添加插件").click()
  await expect(page.getByRole("alert")).toContainText("JSON 格式无效")
  await expect(page.getByRole("alert")).not.toContainText("fixture-only")
  expect(writes).toHaveLength(0)
  await page.getByLabel("mcpServers 配置").fill('{"mcpServers":{"demo":{"command":"node","args":["sample.js"]}}}')
  await button(page,"添加插件").click()
  await expect(page.getByText(/刚导入/)).toBeVisible()
  expect(writes[0]?.body.mcpServers.demo.type).toBe("stdio")
})

test("model setup keeps drafts and billing paths separate and shows plan usage",async({page})=>{
  await page.addInitScript(()=>{
    const base={runtime:"开发环境",office:true,chat:"",chats:[],image:"",images:[],chatEfforts:{},turns:300,sources:{}}
    window.cook={onLost:()=>()=>{},call:async input=>{
      const request=input as Record<string,string>
      const {action,provider}=request
      if(action==="status")return {...base,provider:"openrouter"}
      if(action==="profile")return {...base,provider}
      if(action==="chatgptLogin"&&!sessionStorage.getItem("attempted")){
        sessionStorage.setItem("attempted","yes")
        throw Error("无法下载 ChatGPT 验签公钥（KEY_NETWORK），请检查网络或代理后重试。")
      }
      if(action==="chatgptLogin")return {...base,provider,account:"one",sources:{chatgpt:"Fixture",openrouter:"saved"},
        image:"openai/gpt-image-2.5-flare",images:["openai/gpt-image-2.5-flare"],
        accounts:[{id:"one",label:"Fixture",connected:true,signedIn:true}]}
      if(action==="models")return {chats:["alpha/chat"],modelLabels:{"alpha/chat":"GPT Fixture"}}
      if(action==="save"){
        sessionStorage.setItem("saved-provider",JSON.stringify(request))
        return {...base,provider,chat:request.chat,chats:[request.chat],sources:{chatgpt:"Fixture"}}
      }
      if(action==="manageUsage")sessionStorage.setItem("usage","opened")
      return {}
    }}
  })
  const writes=await workspace(page,true,{...catalog,image:{default:"openai/gpt-image-2.5-flare",available:["openai/gpt-image-2.5-flare"]}})
  await page.getByLabel("OpenRouter API Key").fill("router-draft")
  await button(page,"OpenAI API").click()
  const project=page.getByLabel("OpenAI API Key")
  await expect(project).toHaveValue("")
  await project.fill("project-draft")
  await button(page,"ChatGPT").click()
  await expect(button(page,"进入工作台")).toBeDisabled()
  await button(page,"使用 ChatGPT 登录").click()
  await expect(page.getByText(/KEY_NETWORK/)).toBeVisible()
  await button(page,"重试").click()
  await button(page,"知道了").click()
  await button(page,"获取可选模型").click()
  await page.getByRole("option",{name:"GPT Fixture"}).click()
  await expect(page.locator("#image-id")).toHaveCount(0)
  await expect(button(page,"获取可选图像模型")).toHaveCount(0)
  await shot(page,"plan-no-images")
  await page.getByLabel("进入后开启新手引导").uncheck()
  await button(page,"进入工作台").click()
  await expect(page.locator(".controls")).not.toContainText("套餐")
  await button(page,"查看用量").click()
  await button(page,"管理 ChatGPT 套餐用量").click()
  await page.getByTitle("关闭",{exact:true}).click()
  const saved=await page.evaluate(()=>sessionStorage.getItem("saved-provider")!)
  expect(JSON.parse(saved)).toMatchObject({account:"one",provider:"chatgpt",chat:"alpha/chat"})
  expect(saved).not.toContain("draft")
  expect(JSON.parse(saved)).not.toHaveProperty("image")
  expect(JSON.parse(saved).modelChanges).not.toHaveProperty("image")
  await expect(button(page,"图像模型")).toHaveCount(0)
  await page.locator(".input textarea").fill("总结今天的会议")
  await button(page,"发送").click()
  await expect.poll(()=>writes.filter(w=>w.path==="runs").length).toBe(1)
  expect(writes.find(w=>w.path==="runs")!.body).not.toHaveProperty("image_model")
  expect(await page.evaluate(()=>sessionStorage.getItem("usage"))).toBe("opened")
})

test("OpenAI project images use the draft project key and can be disabled at send time",async({page})=>{
  await page.addInitScript(()=>{
    const base={provider:"openai",runtime:"开发环境",office:true,chat:"gpt-test",chats:["gpt-test"],
      image:"",images:[],chatEfforts:{},turns:300,sources:{}}
    window.cook={onLost:()=>()=>{},call:async input=>{
      const r=input as Record<string,string>
      if(r.action==="status")return base
      if(r.action==="models"&&r.kind==="image"){
        if(r.provider!=="openai"||r.openai!=="draft-project"||"openrouter" in r)throw Error("wrong credential")
        return {images:["gpt-image-2.5-flare","gpt-image-2.5-sunburst"]}
      }
      if(r.action==="models")return {chats:["gpt-test"]}
      if(r.action==="save"){
        sessionStorage.setItem("chosen-image",r.image)
        return {...base,image:r.image,images:[r.image],sources:{openai:"saved"}}
      }
      return {}
    }}
  })
  const model="gpt-image-2.5-flare"
  const writes=await workspace(page,true,{chat:{default:"gpt-test",available:["gpt-test"]},image:{default:model,available:[model]}})
  await page.getByLabel("OpenAI API Key").fill("draft-project")
  await button(page,"获取可选图像模型").click()
  await expect(page.getByRole("option",{name:model})).toBeVisible()
  await shot(page,"openai-images")
  await page.getByRole("option",{name:model}).click()
  await page.getByLabel("进入后开启新手引导").uncheck()
  await button(page,"进入工作台").click()
  await expect(button(page,"图像模型")).toHaveCount(0)
  await button(page,"对话模型").click()
  await button(page,"本次任务设置").click()
  await expect(button(page,"图像模型")).toContainText(model)
  expect(await page.evaluate(()=>sessionStorage.getItem("chosen-image"))).toBe(model)
  await button(page,"图像模型").click()
  await page.getByRole("option",{name:"不使用图像模型"}).click()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.locator(".input textarea").fill("只写文案")
  await button(page,"发送").click()
  await expect.poll(()=>writes.find(w=>w.path==="runs")?.body).toMatchObject({disable_image:true,image_model:null})
})

test("usage weights cache reads by measured inputs and indicates missing reports",async({page})=>{
  await workspace(page)
  await page.route("**/v1/usage**",route=>route.fulfill({json:[
    {model:"gpt-test",provider:"chatgpt",transport:"websocket",api:"responses",input:900,output:50,total:950,
      cached:800,reasoning:30,calls:2,continued:1,cacheInput:900,cacheCalls:2,totalCalls:2},
    {model:"demo/test",provider:"openrouter",api:"responses",input:100,output:10,total:110,cached:0,
      reasoning:null,calls:1,continued:0,cacheInput:100,cacheCalls:1,totalCalls:1},
    {model:"gpt-image-2.5-flare",provider:"openai",api:"images",input:20,output:800,total:820,
      cached:null,reasoning:null,calls:1,continued:0,cacheInput:0,cacheCalls:0,totalCalls:1},
    {model:"prior",provider:"unknown",input:500,output:null,total:null,partial:500,cached:null,reasoning:null,
      calls:1,continued:0,cacheInput:0,cacheCalls:0,totalCalls:0}
  ]}))
  await button(page,"查看用量").click()
  const metrics=page.locator(".usage-panel > .usage-metrics b")
  await expect(metrics).toHaveText(["≥ 1,560","1,500","60","80.0%"])
  await expect(page.getByText(/共 4 次调用/)).toBeVisible()
  await expect(page.locator(".image-usage")).toContainText("OpenAI API · gpt-image-2.5-flare · 1 张 · 820 Token")
  await expect(button(page,"当前会话")).toBeDisabled()
  await shot(page,"usage")
  await button(page,"全部").click()
  await page.setViewportSize({width:390,height:800})
  await expect(metrics).toHaveCount(4)
  expect(await page.locator("dialog").evaluate(d=>d.scrollWidth<=d.clientWidth)).toBeTruthy()
})


test("compact composer stays on one line and sidebar shortcuts remain usable",async({page})=>{
  await page.addInitScript(()=>{
    window.cook={onLost:()=>()=>{},call:async input=>{
      const {action}=input as Record<string,string>
      if(action==="models")return {chats:["gpt-test"],modelLabels:{"gpt-test":"GPT-6.3-Astra"}}
      return {provider:"chatgpt",runtime:"开发环境",office:true,sources:{chatgpt:"Fixture"},chat:"gpt-test",
        chats:["gpt-test"],chatEfforts:{"gpt-test":"xhigh"},images:[],image:"",turns:300}
    }}
  })
  await workspace(page,true,{chat:{default:"gpt-test",available:["gpt-test"]},image:catalog.image})
  const actions=page.locator("nav .nav-actions")
  await expect(actions.locator("button")).toHaveCount(3)
  await expect(button(page,"对话模型")).toContainText("GPT-6.3-Astra")
  await expect(page.locator("nav > button")).toHaveText(["新会话","定时任务","插件","个人助理","工作流"])
  await expect(page.locator(".controls")).not.toContainText(/扩展|管理用量|ChatGPT 套餐/)
  await expect(page.locator(".controls [aria-label=图像模型]")).toHaveCount(0)
  await expect(page.locator(".nav-top")).toBeVisible()
  expect(await page.locator(".nav-top").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
  await button(page,"收件箱").click()
  await expect(page.getByRole("dialog",{name:"收件箱"})).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  for(const width of [1280,960,780,390,320]){
    if(width===390)await page.getByTitle("切换侧栏").click()
    await page.setViewportSize({width,height:720})
    const bar=page.locator(".input .controls")
    await expect(bar).toBeVisible()
    expect(await bar.evaluate(el=>{
      const boxes=Array.from(el.children,n=>n.getBoundingClientRect())
      const centers=boxes.map(b=>b.y+b.height/2)
      return el.scrollWidth<=el.clientWidth+1&&Math.max(...centers)-Math.min(...centers)<2
    })).toBeTruthy()
    if(width===1280||width===390)await shot(page,"compact-"+width)
  }
})
