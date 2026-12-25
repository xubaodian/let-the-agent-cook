const {app}=require("electron")
const {spawn}=require("node:child_process")
const {randomBytes}=require("node:crypto")
const fs=require("node:fs")
const path=require("node:path")
const win=process.platform==="win32"
const home=app.getPath("home")
const managed=win ? path.join(process.env.LOCALAPPDATA||app.getPath("appData"),"Agent Cook","cli") :
  process.platform==="darwin" ? path.join(home,"Library/Application Support/Agent Cook/cli") :
    path.join(process.env.XDG_DATA_HOME||path.join(home,".local/share"),"agent-cook/cli")
const source=root=>[path.join(root,".venv",win?"Scripts/python.exe":"bin/python"),"-I","-m","agent_cook"]
function candidates(){
  const list=[]
  if(app.isPackaged) {
    try {
      const id=fs.readFileSync(path.join(managed,"current"),"ascii").split(/\r?\n/)[0]
      if(/^[0-9a-f]{40}$/.test(id)){
        const root=path.join(managed,"versions",id)
        if(fs.existsSync(path.join(root,".ready"))&&fs.existsSync(path.join(root,"src/agent_cook/desktop.py")))
          list.push({name:"已安装的 CLI",argv:source(root),id})
      }
    }catch{}
    list.push({name:"内置环境",argv:[path.join(process.resourcesPath,"engine",win?"agent-cook.exe":"agent-cook")]})
  }else list.push({name:"开发环境",argv:source(path.resolve(__dirname,"../../agent"))})
  return list
}
const children=new Set()
let engine, child, endpoint, intentional=false
const spawnEngine=(runner,args,env={})=>{
  const [program,...prefix]=runner.argv
  const processEnv={...process.env, PYTHONUTF8:"1",...env}
  if(runner.id)processEnv.AGENT_COOK_DESKTOP_REVISION=runner.id
  const job=spawn(program,[...prefix,...args],{cwd:home,windowsHide:true,stdio:["pipe","pipe","pipe"],env:processEnv})
  job.stdin.on("error",()=>{})
  children.add(job)
  job.once("close",()=>children.delete(job))
  return job
}

function bridge(runner,input){
  return new Promise((resolve,reject)=>{
    const job=spawnEngine(runner,["__desktop"])
    let result=""
    const timeout=setTimeout(()=>job.kill(),input.action==="prepare"?900000:["browser","chatgptLogin"].includes(input.action)?245000:45000)
    job.stdout.on("data",b=>{result+=b.toString("ascii")})
    job.stderr.resume()
    job.on("error",()=>reject(Error("无法打开本地运行环境，请检查安装。")))
    job.on("close",()=>{
      clearTimeout(timeout)
      try{
        const data=JSON.parse(result)
        if(data.error)reject(Error(data.error))
        else if(runner.id&&input.action==="status"&&!data.extension_center)reject(Error("CLI 版本尚不支持扩展中心。"))
        else resolve(data)
      }catch{reject(Error("本地运行环境未响应，请重试或重新安装。"))}
    })
    job.stdin.end(JSON.stringify(input))
  })
}
async function inspect(){
  let error
  for(const candidate of candidates()){
    try{
      const data=await bridge(candidate,{action:"status"})
      // Fall back to the bundled engine if a managed CLI lacks desktop capabilities.
      if((candidate.id&&(!data.eventBatches||!data.taskRecovery||data.blender===undefined||!data.providerImages||!data.usageStats||!data.personal_local||!data.publish_oauth||!data.chat_publication||!data.chatEfforts||!data.provider||!data.shared_connectors))||data.protocol!==1||data.ready!=="port-v1")continue
      engine=candidate
      return {...data,runtime:engine.name,version:app.getVersion()}
    }catch(e){error=e}
  }
  throw error||Error("未找到兼容的运行环境。")
}
async function idle(){
  if(endpoint){
    const r=await fetch(endpoint.url+"/v1/capabilities",{headers:{Authorization:"Bearer "+endpoint.token},signal:AbortSignal.timeout(4000)})
    if((await r.json()).busy)throw Error("仍有任务在运行，请在任务结束后再保存或更新。")
  }
}
async function start(){
  if(endpoint)return
  const token=randomBytes(32).toString("hex")
  const args=["serve","--local","--port","0","--concurrency","0","--data-dir",path.join(app.getPath("userData"),"service")]
  const oauth=app.isPackaged?path.join(process.resourcesPath,"engine","oauth"):path.resolve(__dirname,"../engine/oauth")
  const job=spawnEngine(engine,args,{AGENT_COOK_SERVER_TOKEN:token,AGENT_COOK_DESKTOP_READY:"port-v1",
    AGENT_COOK_OAUTH_TOOLS:oauth,AGENT_COOK_OAUTH_NODE:process.execPath})
  child=job
  job.stdin.end()
  job.stderr.resume()
  await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>job.kill(),45000)
    let log=""
    const failed=()=>{
      clearTimeout(timer)
      if(child===job){
        const wasReady=!!endpoint
        endpoint=undefined;child=undefined
        if(wasReady&&!intentional)app.emit("cook-crash")
      }
      reject(Error("本地服务未能启动。请关闭重复实例，并检查模型与工作区设置。"))
    }
    job.once("error",failed)
    job.once("close",failed)
    job.stdout.on("data",data=>{
      if(job!==child||endpoint)return
      log=(log+data).slice(-2000)
      const match=log.match(/(?:^|\n)COOK_READY ([1-9]\d{0,4})\r?\n/)
      if(match&&Number(match[1])<=65535){
        clearTimeout(timer)
        endpoint={url:"http://127.0.0.1:"+match[1],token}
        resolve()
      }
    })
  })
}
async function stop(){
  if(!child)return
  intentional=true
  await new Promise(resolve=>{child.once("close",resolve);child.kill()})
  intentional=false
}
let changing=false
async function execute(input){
  if(input.action==="status")return inspect()
  if(!engine)await inspect()
  if(input.action==="start"){await start();return {}}
  // Installed CLI versions may only know the old, text-only catalog.
  if(input.action==="models")return bridge(candidates().at(-1),input)
  if(input.action==="profile")return {...await bridge(engine,input),runtime:engine.name,version:app.getVersion()}
  if(["prepare","test"].includes(input.action))return bridge(engine,input)
  if(!["browser","save","saveSearch","chatgptLogin","chatgptLogout"].includes(input.action)||changing)throw Error("配置更新中，请稍后重试。")
  changing=true
  try{
    await idle()
    // Older managed CLIs can read the shared catalog but silently ignore list edits.
    const writer=input.action==="save"&&input.modelChanges?candidates().at(-1):engine
    const current=input.action==="chatgptLogout"?await bridge(engine,{action:"status"}):null
    const value=await bridge(writer,input)
    if(current?.provider==="chatgpt"&&current.account===input.account)await stop()
    if(["save","saveSearch"].includes(input.action)){await idle();await stop();await start()}
    return {...value,runtime:engine.name,version:app.getVersion()}
  }finally{changing=false}
}
module.exports={execute,idle,start,stop,local:()=>endpoint,quit:()=>{
  intentional=true
  for(const p of children)p.kill()
}}
