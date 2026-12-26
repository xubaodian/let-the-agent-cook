// Smoke-test the packaged renderer against the real local Python service. No LLM call.
import { _electron as electron, expect } from "@playwright/test"
import {mkdtemp, rm, mkdir, writeFile, readFile} from "node:fs/promises"
import {createServer} from "node:http"
import {tmpdir} from "node:os"
import path from "node:path"

const data=await mkdtemp(path.join(tmpdir(),"cook smoke "))
// The desktop UI job runs on Ubuntu. Use a clean profile and a provider fixture.
const config=path.join(data,"config","agent-cook")
await mkdir(config,{recursive:true})
await writeFile(path.join(config,"models.json"),JSON.stringify({chat:{available:["fixture/chat"]}}))
const requests=[],cursors={a:[],b:[]}
let completed=false
const service=createServer((req,res)=>{
  requests.push([req.url,req.headers.authorization])
  res.setHeader("content-type","application/json")
  if(req.headers.authorization!=="Bearer fixture-remote"){res.writeHead(401);return res.end("{}")}
  if(req.url==="/v1/runs/site/artifacts/asset/web-preview"){
    const form=new FormData()
    form.append("index.html",new Blob(['<button>Start</button><script type="module" src="main.js"></script>'],{type:"text/html"}),"asset")
    form.append("main.js",new Blob([`
      const button=document.querySelector('button')
      button.onclick=async()=>{button.textContent=await (await fetch('./scene.glb')).text()}
      button.textContent='Ready'
    `],{type:"text/javascript"}),"asset")
    form.append("scene.glb",new Blob(["glTF"],{type:"model/gltf-binary"}),"asset")
    const response=new Response(form)
    res.setHeader("content-type",response.headers.get("content-type"))
    response.arrayBuffer().then(buf=>res.end(Buffer.from(buf)))
    return
  }
  const match=/^\/v1\/runs\/([ab])\/events(?:\?.*)?$/.exec(req.url)
  if(match){
    const id=match[1],cursor=Number(req.headers["last-event-id"])
    cursors[id].push(cursor)
    const events=cursor===0?[
      {seq:1,type:"run.started",data:{}},
      {seq:2,type:"message.delta",data:{turn:1,text:"进度-"+id}},
    ]:completed&&id==="a"?[{seq:3,type:"run.completed",data:{}}]:[]
    res.setHeader("content-type","text/event-stream")
    return res.end(events.map(e=>"data: "+JSON.stringify(e)+"\n\n").join(""))
  }
  const payload={
    "/v1/sessions":["a","b"].map(id=>({id,name:"并行会话-"+id,project_id:null})),
    "/v1/sessions/a":[{run_id:"a",model:"fixture/remote",task:"任务 A",artifacts:[],
      status:completed?"succeeded":"running",text:completed?"已完成 A":""}],
    "/v1/sessions/b":[{run_id:"b",model:"fixture/remote",task:"任务 B",artifacts:[],status:"running"}],
    "/v1/models":{chat:{default:"fixture/remote",available:["fixture/remote"]},image:{default:null,available:[]}},
    "/v1/capabilities":{workspace:false},
    "/v1/personal":{goals:[],rules:[],items:[],drafts:[],connections:{recipients:[]}},
    "/v1/projects":[{id:"remote",name:"异地项目"}]
  }
  res.end(JSON.stringify(payload[req.url]||[]))
})
await new Promise(resolve=>service.listen(0,"127.0.0.1",resolve))
const desktop=await electron.launch({args:["--user-data-dir="+data,".","--local"],
  env:{...process.env,XDG_CONFIG_HOME:path.dirname(config),OPENROUTER_API_KEY:"fixture-only",OPENROUTER_MODEL:""}})
try {
  const page=await desktop.firstWindow()
  page.on("pageerror",error=>console.error(error.message))
  await page.getByText("连接 OpenRouter",{exact:true}).waitFor({timeout:30000})
  await page.getByLabel("对话模型").fill("fixture/other")
  await page.getByRole("button",{name:"加入列表"}).click()
  await page.getByLabel("对话模型").fill("fixture/chat")
  await page.getByRole("group",{name:"默认推理档位"}).getByRole("button",{name:"高",exact:true}).click()
  await page.locator("#image-id").fill("fixture/image")
  await page.getByRole("button",{name:"加入列表"}).click()
  await page.getByRole("button",{name:"清除默认"}).click()
  await page.getByText("进入工作台").click()
  await page.getByText("跳过引导，返回工作台").click({timeout:30000})
  await page.getByRole("button",{name:"新会话",exact:true}).waitFor({timeout:30000})
  // Exercise the real isolated window with a local, authenticated multipart response.
  const preview=desktop.waitForEvent("window")
  await desktop.evaluate(async({app,BrowserWindow},url)=>{
    const load=process.getBuiltinModule("node:module").createRequire(app.getAppPath()+"/package.json")
    await load("./electron/preview.cjs").openPreview({url,token:"fixture-remote"},
      {run:"site",artifact:"asset"},BrowserWindow.getAllWindows()[0])
  },"http://127.0.0.1:"+service.address().port)
  const scene=await preview
  await scene.getByRole("button",{name:"Ready"}).click()
  await expect(scene.getByText("glTF",{exact:true})).toBeVisible()
  expect(await scene.evaluate(()=>[typeof window.cook,typeof window.require,typeof window.process])).toEqual(
    ["undefined","undefined","undefined"])
  expect(await scene.evaluate(()=>fetch("cook://desktop/v1/models").then(()=>false,()=>true))).toBe(true)
  expect(await scene.evaluate(url=>fetch(url).then(()=>false,()=>true),
    "http://127.0.0.1:"+service.address().port+"/untrusted")).toBe(true)
  expect(requests.some(([url])=>url==="/untrusted")).toBe(false)
  await scene.close()
  const stored=await readFile(path.join(config,"agent-cook.json"),"utf8")
  expect(stored).not.toContain("fixture-only")
  expect(JSON.parse(stored).models.chat).toEqual({default:"fixture/chat",available:["fixture/chat","fixture/other"]})
  expect(JSON.parse(stored).models.chat_efforts).toEqual({"fixture/chat":"high"})
  expect(JSON.parse(stored).models.image).toEqual({default:null,available:["fixture/image"]})
  await page.reload()
  await page.getByRole("button",{name:"新会话",exact:true}).waitFor({timeout:30000})
  await expect(page.getByRole("button",{name:"推理档位",exact:true})).toHaveText("高")
  await page.getByRole("button",{name:"模型设置"}).click()
  await expect(page.getByLabel("对话模型").filter({visible:true}).last()).toHaveValue("fixture/chat")
  await page.getByText("返回工作台").click()
  await page.getByRole("button",{name:"插件",exact:true}).click()
  await page.getByRole("button",{name:"技能",exact:true}).click()
  await expect(page.getByLabel("pptx",{exact:true})).toBeChecked()
  await page.getByRole("button",{name:"添加",exact:true}).click()
  await page.getByRole("button",{name:"导入技能"}).click()
  await page.getByLabel("添加方式").selectOption("skill")
  await page.getByRole("button",{name:"导入技能"}).click()
  await expect(page.getByLabel("my-skill",{exact:true})).not.toBeChecked()
  await page.getByLabel("my-skill",{exact:true}).check()
  await page.getByRole("button",{name:"保存选择"}).click()
  await expect(page.getByText("已保存，下一次任务生效。")).toBeVisible()
  await page.getByRole("button",{name:"添加",exact:true}).click()
  await page.getByRole("button",{name:"添加 MCP 服务"}).click()
  await page.getByLabel("服务名称").fill("smoke-mcp")
  await page.getByLabel("服务地址").fill("https://example.org/mcp")
  await page.getByRole("button",{name:"添加插件",exact:true}).click()
  await expect(page.getByRole("button",{name:"smoke-mcp · 自定义插件"})).toContainText("等待连接")
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByRole("button",{name:"查看用量"}).click()
  await expect(page.getByText(/还没有可用的调用记录/)).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await expect(page.getByTitle("选择会话扩展")).toHaveCount(0)
  await page.getByRole("button",{name:"插件",exact:true}).click()
  await page.getByRole("button",{name:"技能",exact:true}).click()
  await page.getByLabel("配置范围").selectOption("session")
  await expect(page.getByLabel("my-skill",{exact:true})).toBeChecked()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByTitle("新建项目").click()
  await page.getByLabel("名称",{exact:true}).fill("桌面测试")
  await page.getByRole("button",{name:"保存",exact:true}).click()
  await expect(page.locator(".tree")).toContainText("桌面测试")
  await page.getByText("定时任务",{exact:true}).click()
  await page.getByText("新建定时任务").click()
  await page.getByLabel("任务名称").fill("每日测试")
  await page.getByLabel("任务说明").fill("演练停用计划")
  await page.getByLabel("启用计划").uncheck()
  await page.getByText("保存计划").click()
  await expect(page.getByText("未启用",{exact:true})).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByRole("button",{name:"个人助理",exact:true}).click()
  await expect(page.getByText("本机运行",{exact:true})).toBeVisible()
  await expect(page.getByLabel("关闭窗口后保持运行")).not.toBeChecked()
  await page.getByRole("button",{name:"连接应用",exact:true}).click()
  await expect(page.getByRole("button",{name:"GitHub",exact:true})).toBeVisible()
  await page.getByTitle("关闭",{exact:true}).click()
  await page.getByRole("button",{name:"个人助理",exact:true}).click()
  await page.getByRole("button",{name:"目标",exact:true}).click()
  await page.locator("textarea[name=text]").fill("验证我的项目")
  await page.getByRole("button",{name:"保存目标"}).click()
  await expect(page.locator("section").getByText("验证我的项目")).toBeVisible()
  await page.getByRole("button",{name:"记忆",exact:true}).click()
  await page.getByLabel("偏好或背景").fill("报告先写结论")
  await page.getByText("保存记忆").click()
  await expect(page.getByText("报告先写结论",{exact:true})).toBeVisible()
  await page.getByText("删除记忆").click()
  await page.getByText("确认删除").click()
  await expect(page.getByText("报告先写结论",{exact:true})).toHaveCount(0)
  await page.getByRole("button",{name:"远程助理",exact:true}).click()
  await page.getByLabel("服务器地址").fill("http://127.0.0.1:"+service.address().port)
  await page.getByLabel("服务令牌").fill("fixture-remote")
  await page.getByText("验证并连接").click()
  const next=desktop.waitForEvent("window")
  await page.getByText("打开远程工作台").click()
  const remote=await next
  await expect(remote.getByText("远程个人助理",{exact:true})).toBeVisible()
  await expect(remote.locator(".tree")).toContainText("异地项目")
  await expect(remote.locator(".tree")).not.toContainText("桌面测试")
  expect(await remote.evaluate(()=>window.cook)).toBeUndefined()
  await expect(page.locator(".tree")).toContainText("桌面测试")
  await expect(page.locator(".tree")).not.toContainText("异地项目")
  await remote.getByTitle("关闭",{exact:true}).click()
  for(let i=0;i<8;i++){
    const id=i%2?"b":"a"
    await remote.getByRole("button",{name:"并行会话-"+id,exact:true}).click()
    await expect(remote.locator("article")).toContainText("进度-"+id)
  }
  await expect.poll(()=>cursors.b).toContain(2)
  expect(cursors.a.filter(n=>n===0)).toHaveLength(1)
  expect(cursors.b.filter(n=>n===0)).toHaveLength(1)
  expect(requests.some(([path])=>path==="/v1/runs/b/events?follow=false")).toBeTruthy()
  await remote.getByRole("button",{name:"并行会话-a",exact:true}).click()
  await expect(remote.locator("article")).toContainText("进度-a")
  completed=true
  await expect(remote.locator("article")).toContainText("已完成 A")
  expect(requests.every(([,auth])=>auth==="Bearer fixture-remote")).toBeTruthy()
  const closed=remote.waitForEvent("close")
  await page.getByText("断开并移除本机凭据").click()
  await closed
  await expect(page.getByLabel("服务器地址")).toBeVisible()
} finally {
  service.close()
  await desktop.close()
  await rm(data,{recursive:true,force:true,maxRetries:3})
}
