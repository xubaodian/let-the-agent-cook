const {contextBridge,ipcRenderer}=require("electron")
if(process.isMainFrame)contextBridge.exposeInMainWorld("cook",{
  call: input=>ipcRenderer.invoke("cook",input),
  onLost: callback=>{
    const handler=()=>callback()
    ipcRenderer.on("service-lost",handler)
    return ()=>ipcRenderer.removeListener("service-lost",handler)
  }
})
