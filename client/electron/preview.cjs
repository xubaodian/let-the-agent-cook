// Only the main process sees the authenticated service. The preview has its own
// non-persistent partition, no preload, and a protocol backed by validated files.
const {randomUUID}=require("node:crypto")

const scheme="cook-preview"
const policy=[
  "default-src 'none'", "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:",
  "style-src 'self' 'unsafe-inline'", "img-src 'self' blob: data:", "media-src 'self' blob: data:",
  "font-src 'self' data:", "connect-src 'self' blob: data:", "worker-src 'self' blob:",
  "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'", "object-src 'none'"
].join("; ")

function local(url,host){
  try{
    const u=new URL(url)
    return u.protocol===scheme+":" && u.host===host && !u.username && !u.password
  }catch{return false}
}

function serve(files,host,request){
  if(request.method!=="GET"||!local(request.url,host))return new Response(null,{status:403})
  let name
  try{name=decodeURIComponent(new URL(request.url).pathname.slice(1))}
  catch{return new Response(null,{status:400})}
  const file=files.get(name||"index.html")
  if(!file)return new Response(null,{status:404})
  return new Response(file,{headers:{"Content-Type":file.type,"Content-Security-Policy":policy,
    "Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","Cache-Control":"no-store",
    "X-DNS-Prefetch-Control":"off","Permissions-Policy":"camera=(), microphone=(), geolocation=(), usb=()"}})
}

async function readSite(fetch,target,input){
  const id=value=>typeof value==="string"&&/^[a-zA-Z0-9_-]{1,128}$/.test(value)
  if(!target||!id(input.run)||!id(input.artifact))throw Error("请选择本地交付的网页。")
  const url=target.url+"/v1/runs/"+input.run+"/artifacts/"+input.artifact+"/web-preview"
  const result=await fetch(url,{headers:{Authorization:"Bearer "+target.token},
    redirect:"error",credentials:"omit",signal:AbortSignal.timeout(90000)})
  if(!result.ok)throw Error((await result.json().catch(()=>({}))).detail||"读取网页失败，请重新生成预览包。")
  const files=new Map(await result.formData())
  if(!files.has("index.html"))throw Error("缺少预览入口。")
  return files
}

let active,opening=false
async function openPreview(target,input,parent){
  if(opening)throw Error("正在准备另一个预览。")
  opening=true
  try{
    const {BrowserWindow,session,net}=require("electron")
    const files=await readSite((...args)=>net.fetch(...args),target,input)
    if(parent.isDestroyed())return
    if(active&&!active.isDestroyed())active.destroy()
    const host=randomUUID()
    const isolated=session.fromPartition("preview-"+host,{cache:false})
    isolated.setPermissionCheckHandler(()=>false)
    isolated.setPermissionRequestHandler((_window,_kind,answer)=>answer(false))
    isolated.on("will-download",event=>event.preventDefault())
    isolated.webRequest.onBeforeRequest((details,done)=>{
      const allowed=local(details.url,host)||/^(blob|data):/.test(details.url)
      done({cancel:!allowed})
    })
    isolated.protocol.handle(scheme,request=>serve(files,host,request))
    const win=new BrowserWindow({parent,width:1200,height:800,minWidth:360,minHeight:320,show:false,
      title:"本地交互预览 · Agent Cook",autoHideMenuBar:true,backgroundColor:"#101114",
      webPreferences:{session:isolated,sandbox:true,contextIsolation:true,nodeIntegration:false,
        webviewTag:false,webSecurity:true,disableDialogs:true,devTools:false,plugins:false}})
    active=win
    win.removeMenu()
    win.on("page-title-updated",event=>event.preventDefault())
    const wc=win.webContents
    wc.setWindowOpenHandler(()=>({action:"deny"}))
    wc.setWebRTCIPHandlingPolicy("disable_non_proxied_udp")
    wc.on("will-navigate",(event,url)=>{if(!local(url,host))event.preventDefault()})
    wc.on("will-attach-webview",event=>event.preventDefault())
    win.once("closed",()=>{
      isolated.protocol.unhandle(scheme)
      files.clear()
      if(active===win)active=undefined
    })
    try{
      await win.loadURL(scheme+"://"+host+"/index.html")
      win.show()
    }catch{
      if(!win.isDestroyed())win.destroy()
      throw Error("交互预览启动失败。请检查网页入口与本地资源。")
    }
  }finally{opening=false}
}

module.exports={scheme,openPreview,readSite,serve}
