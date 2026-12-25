const {app,BrowserWindow,ipcMain,net,protocol,session,shell}=require("electron")
const path=require("node:path")
const {pathToFileURL}=require("node:url")
const background=require("./background.cjs")
const runtime=require("./runtime.cjs")
const preview=require("./preview.cjs")
const remote=require("./remote.cjs")
const page="cook://desktop/"
const dist=path.resolve(__dirname,"../dist")
let win,updater,update={state:"idle"}
protocol.registerSchemesAsPrivileged([{scheme:"cook",privileges:{
  standard:true,secure:true,supportFetchAPI:true,stream:true,corsEnabled:true
}},{scheme:preview.scheme,privileges:{standard:true,secure:true,supportFetchAPI:true,stream:true,corsEnabled:true}}])
function setUpdate(state,message=""){update={state,message}}
function configureUpdates(){
  if(!app.isPackaged)return
  // Previews have no signed updater feed. Never mix their assets with stable updates.
  if(app.getVersion().includes("-preview."))return setUpdate("preview",app.getVersion())
  const {autoUpdater}=require("electron-updater")
  updater=autoUpdater
  updater.autoDownload=false
  updater.autoInstallOnAppQuit=false
  updater.on("checking-for-update",()=>setUpdate("checking"))
  updater.on("update-available",info=>{
    setUpdate("available",info.version)
    updater.downloadUpdate().catch(()=>setUpdate("error"))
  })
  updater.on("download-progress",p=>setUpdate("downloading",Math.round(p.percent)+"%"))
  updater.on("update-not-available",()=>setUpdate("current"))
  updater.on("update-downloaded",info=>setUpdate("ready",info.version))
  updater.on("error",()=>setUpdate("error"))
  updater.checkForUpdates().catch(()=>setUpdate("error"))
}
async function serve(req,host,target){
  const url=new URL(req.url)
  if(url.host!==host)return new Response(null,{status:403})
  if(url.pathname.startsWith("/v1/")){
    if(!target)return new Response(null,{status:503})
    const headers=new Headers({Authorization:"Bearer "+target.token})
    for(const key of ["content-type","last-event-id","idempotency-key"])
      if(req.headers.has(key))headers.set(key,req.headers.get(key))
    return net.fetch(target.url+url.pathname+url.search,{headers,method:req.method,redirect:"error",
      credentials:"omit",signal:req.signal,body:req.body?await req.arrayBuffer():undefined})
  }
  const file=path.resolve(dist,"."+decodeURIComponent(url.pathname==="/"?"/index.html":url.pathname))
  if(!file.startsWith(dist+path.sep))return new Response(null,{status:404})
  return net.fetch(pathToFileURL(file).href)
}
const googleSetup=require("./google-setup.cjs")(()=>app.getPath("downloads"),url=>shell.openExternal(url),async body=>{
  const local=runtime.local()
  if(!local)throw Error()
  const res=await net.fetch(local.url+"/v1/connections/google/client",{
    method:"PUT",headers:{Authorization:"Bearer "+local.token,"Content-Type":"application/json"},
    redirect:"error",credentials:"omit",body:JSON.stringify(body)
  })
  if(!res.ok)throw Error()
})
async function command(event,input){
  if(event.sender!==win.webContents||event.senderFrame!==win.webContents.mainFrame||
      event.senderFrame.url!==page)throw Error("Invalid renderer")
  switch(input.action){
    case "googleStart":case "googleCheck":case "googleConfirm":case "googleStop":return googleSetup(input)
    case "directory":return (await require("electron").dialog.showOpenDialog(win,{properties:["openDirectory"]})).filePaths[0]
    case "background":return background.configure(input)
    case "showInbox":return background.show()
    case "remoteStatus":return remote.status()
    case "remoteConnect":return remote.pair(input)
    case "remoteForget":return remote.forget()
    case "remoteOpen":return remote.open(serve)
    case "remoteBadge":return remote.badge()
    case "publishLogin":{
      const url=new URL(input.url)
      const allowed=input.provider==="github"?url.href==="https://github.com/login/device":
        input.provider==="cloudflare"&&url.origin==="https://dash.cloudflare.com"&&!url.username&&!url.password&&
        !url.hash&&/^[?]user_code=[A-Za-z0-9-]{6,25}$/.test(url.search)
      if(!allowed)throw Error("授权地址无效。")
      if(input.provider==="github"&&typeof input.code==="string"&&/^[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(input.code)){
        // Only the user-facing one-time code, never access or refresh tokens.
        require("electron").clipboard.writeText(input.code)
      }
      return shell.openExternal(url.href)
    }
    case "manageUsage":return shell.openExternal("https://chatgpt.com/settings/usage")
    case "openaiKeys":return shell.openExternal("https://platform.openai.com/api-keys")
    case "blenderSite":return shell.openExternal("https://www.blender.org/download/")
    case "webPreview":return preview.openPreview(runtime.local(),input,win)
    case "officeSite":return shell.openExternal("https://www.libreoffice.org/download/")
    case "updates":return update
    case "check":
      if(update.state==="preview"){
        await shell.openExternal("https://github.com/xubaodian/let-the-agent-cook/releases")
        return update
      }
      if(!updater)return {state:"dev"}
      await updater.checkForUpdates()
      return update
    case "install":
      if(updater&&update.state==="ready"){
        await runtime.idle();await runtime.stop();background.prepareQuit();updater.quitAndInstall(false,true)
      }
      return update
    default:return runtime.execute(input)
  }
}
async function open(){
  remote.restore()
  protocol.handle("cook",req=>serve(req,"desktop",runtime.local()))
  ipcMain.handle("cook",command)
  win=new BrowserWindow({width:1440,height:920,minWidth:840,minHeight:580,
    backgroundColor:"#fafaf9",autoHideMenuBar:true,
    webPreferences:{preload:path.join(__dirname,"preload.cjs"),nodeIntegration:false,
      contextIsolation:true,sandbox:true,webviewTag:false}})
  session.defaultSession.setPermissionRequestHandler((wc,permission,done,details)=>{
    done(wc===win.webContents&&permission==="notifications"&&details.isMainFrame&&wc.getURL()===page)
  })
  background.attach(win)
  win.on("closed",()=>{app.quit()})
  win.webContents.on("will-navigate",e=>e.preventDefault())
  win.webContents.setWindowOpenHandler(({url})=>{
    if(url.startsWith("https://"))shell.openExternal(url)
    return {action:"deny"}
  })
  await win.loadURL(page)
  try{configureUpdates()}catch{setUpdate("error")}
}
app.on("cook-crash",()=>{if(!win.isDestroyed()){background.show();win.webContents.send("service-lost")}})
if(!app.requestSingleInstanceLock())app.quit()
else{
  app.on("second-instance",background.show)
  app.whenReady().then(open).catch(err=>{require("electron").dialog.showErrorBox("无法打开 Agent Cook",err.message);app.quit()})
}
app.on("window-all-closed",()=>app.quit())
app.on("will-quit",runtime.quit)
