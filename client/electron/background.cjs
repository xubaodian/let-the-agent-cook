// Only the main process manages window lifetime and login items.
const {app, Menu, Tray, nativeImage}=require("electron")
const fs=require("node:fs")
const path=require("node:path")
let tray, quitting=false, windowRef
const preference=()=>path.join(app.getPath("userData"),"run-in-background")
const autostart=()=>path.join(process.env.XDG_CONFIG_HOME||path.join(app.getPath("home"),".config"),"autostart","agent-cook-desktop.desktop")
function login(open){
  if(!app.isPackaged)return false
  if(process.platform!=="linux"){
    if(open!==undefined)app.setLoginItemSettings({openAtLogin:open})
    return app.getLoginItemSettings().openAtLogin
  }
  const dest=autostart()
  if(open){
    const exe=(process.env.APPIMAGE||process.execPath).replace(/[%]/g,"%%").replace(/["$\\\x60]/g,c=>"\\\\"+c)
    if(/[\r\n]/.test(exe))throw Error("安装路径不支持自动启动。")
    fs.mkdirSync(path.dirname(dest),{recursive:true})
    fs.writeFileSync(dest,'[Desktop Entry]\nType=Application\nName=Agent Cook Desktop\nExec="'+exe+'"\n',{mode:0o600})
  }else if(open===false)fs.rmSync(dest,{force:true})
  return fs.existsSync(dest)
}
function show(){
  if(!windowRef||windowRef.isDestroyed())return
  if(windowRef.isMinimized())windowRef.restore()
  windowRef.show()
  windowRef.focus()
}
function enable(){
  if(tray)return
  let icon=nativeImage.createFromPath(path.resolve(__dirname,"../assets/icon.png"))
  if(icon.isEmpty())throw Error("未找到托盘图标，请重新安装。开发环境请运行 node icon.mjs。")
  const size=process.platform==="darwin"?18:24
  tray=new Tray(icon.resize({width:size,height:size}))
  tray.setToolTip("Agent Cook · 本机助理")
  tray.setContextMenu(Menu.buildFromTemplate([
    {label:"打开工作台",click:show},
    {type:"separator"},
    {label:"完全退出 Agent Cook",click:()=>app.quit()}
  ]))
  tray.on("click",show)
}
function configure(input={}){
  if(typeof input.background==="boolean"){
    if(input.background){
      enable()
      fs.writeFileSync(preference(),"1",{mode:0o600})
    }else{
      fs.rmSync(preference(),{force:true})
      tray?.destroy()
      tray=undefined
    }
  }
  return {background:!!tray,login:login(typeof input.login==="boolean"?input.login:undefined),packaged:app.isPackaged}
}
function attach(win){
  windowRef=win
  if(fs.existsSync(preference())){
    try{enable()}catch{/* Keep the window openable if the OS has no usable tray. */}
  }
  app.on("before-quit",()=>{quitting=true})
  app.on("before-quit-for-update",()=>{quitting=true})
  app.on("activate",show)
  win.on("close",event=>{
    if(!quitting&&tray){event.preventDefault();win.hide()}
  })
}
module.exports={attach,show,configure,prepareQuit:()=>{quitting=true}}
