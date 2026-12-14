const {app, BrowserWindow, net, safeStorage, session, shell}=require("electron")
const fs=require("node:fs")
const path=require("node:path")
let target, remoteWindow, partition, remembered=false
const page="cook://remote/"
const filename=()=>path.join(app.getPath("userData"),"service.enc")
function canStore(){
  return safeStorage.isEncryptionAvailable() &&
    (process.platform!=="linux" || safeStorage.getSelectedStorageBackend()!=="basic_text")
}
function parse(address,token){
  const url=new URL(address)
  if(url.username||url.password||url.pathname!=="/"||url.search||url.hash||
    !(url.protocol==="https:" || (url.protocol==="http:" && url.hostname==="127.0.0.1"))){
    throw Error("请输入服务的 HTTPS 根地址")
  }
  if(typeof token!=="string"||!token.trim()||token.length>4096||/[^!-~]/.test(token.trim()))
    throw Error("请检查服务令牌")
  return {url:url.origin,token:token.trim()}
}
function restore(){
  try{
    if(!fs.existsSync(filename())||!canStore())return
    const value=JSON.parse(safeStorage.decryptString(fs.readFileSync(filename())))
    target=parse(value.url,value.token)
    remembered=true
  }catch{/* A locked or rotated system key must not block local startup. */}
}
function status(){
  return {address:target?.url||"",remembered,available:canStore(),saved:fs.existsSync(filename())}
}
async function check(value,path){
  const response=await net.fetch(value.url+"/v1/"+path,{
    headers:{Authorization:"Bearer "+value.token},credentials:"omit",redirect:"error",
    cache:"no-store",signal:AbortSignal.timeout(10000)
  })
  if(!response.ok)throw Error("服务验证失败，请检查地址和令牌")
  return response.json()
}
async function badge(){
  if(!target)return {connected:false}
  try{
    const items=await check(target,"inbox")
    return {connected:true,unread:items.filter(x=>!x.seen).length}
  }catch{return {connected:true,offline:true}}
}
async function pair(input){
  const value=parse(input.address,input.token)
  try{
    const features=await check(value,"models")
    if(!features.chat?.default||!Array.isArray(await check(value,"inbox")))throw Error()
  }catch{throw Error("无法验证服务，请检查网络、地址和服务令牌")}
  if(input.remember){
    if(!canStore())throw Error("系统密钥库不可用，请取消记住连接后重试")
    const file=filename()
    fs.writeFileSync(file+".tmp",safeStorage.encryptString(JSON.stringify(value)),{mode:0o600})
    fs.renameSync(file+".tmp",file)
  }else fs.rmSync(filename(),{force:true})
  remoteWindow?.destroy()
  remembered=!!input.remember
  target=value
  return status()
}
function forget(){
  remoteWindow?.destroy()
  target=undefined
  remembered=false
  fs.rmSync(filename(),{force:true})
  return status()
}
async function open(serve){
  if(!target)throw Error("请先连接服务")
  if(remoteWindow){remoteWindow.focus();return}
  if(!partition){
    partition=session.fromPartition("cook-remote")
    partition.setPermissionRequestHandler((_wc,_permission,done)=>done(false))
    partition.protocol.handle("cook",req=>serve(req,"remote",target))
  }
  const w=remoteWindow=new BrowserWindow({width:1320,height:860,minWidth:840,minHeight:580,
    title:"Agent Cook · "+target.url,autoHideMenuBar:true,
    webPreferences:{session:partition,sandbox:true,contextIsolation:true,nodeIntegration:false,webviewTag:false}})
  w.on("closed",()=>{if(remoteWindow===w)remoteWindow=undefined})
  w.webContents.on("will-navigate",e=>e.preventDefault())
  w.webContents.on("page-title-updated",e=>e.preventDefault())
  w.webContents.setWindowOpenHandler(({url})=>{
    if(url.startsWith("https://"))shell.openExternal(url)
    return {action:"deny"}
  })
  await w.loadURL(page)
}
module.exports={restore,status,pair,forget,open,badge}
