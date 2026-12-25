// Only the local, trusted main frame can start a short-lived import. A scan
// checks filenames and metadata, never file contents. Import requires a second click.
const fs=require("node:fs/promises")
const {constants}=require("node:fs")
const {randomUUID}=require("node:crypto")
const path=require("node:path")
const personal="https://console.cloud.google.com/auth/overview/personal?apis=ws%2Cwsmcp%2Ctasksmcp&clientType=desktop&isAgent=true"
const pattern=/^client_secret_[a-z0-9_-]+\.apps\.googleusercontent\.com(?: ?\(\d+\))?\.json$/i
const stamp=s=>[s.dev,s.ino,s.size,s.mtimeMs,s.ctimeMs].join("/")
const valid=s=>s.isFile()&&s.nlink===1&&s.size>0&&s.size<=65536

module.exports=function googleSetup(downloads,open,save){
  let session
  function active(id){
    if(!session||session.id!==id||Date.now()>=session.until)
      throw Error("自动检测已结束，请重新开始或选择文件。")
    return session
  }
  return async function run({action,id,ref}){
    if(action==="googleStop"){
      if(session?.id===id)session=undefined
      return
    }
    if(action==="googleStart"){
      const folder=downloads()
      let before
      try{before=new Set((await fs.readdir(folder)).filter(n=>pattern.test(n)))}
      catch{throw Error("无法查看下载目录，请选择手动导入。")}
      const key=randomUUID()
      session={id:key,folder,before,until:Date.now()+600000,candidates:new Map()}
      await open(personal)
      return key
    }
    const state=active(id)
    if(action==="googleCheck"){
      const results=[]
      try{
        for(const name of await fs.readdir(state.folder)){
          if(state.before.has(name)||!pattern.test(name))continue
          const st=await fs.lstat(path.join(state.folder,name)).catch(()=>null)
          if(!st||!valid(st))continue
          const key=stamp(st)
          if(state.candidates.get(name)?.key!==key)state.candidates.set(name,{key,ref:randomUUID()})
          results.push({name,ref:state.candidates.get(name).ref})
          if(results.length===10)break
        }
      }catch{throw Error("无法查看下载目录，请手动选择文件。")}
      return results
    }
    const found=[...state.candidates].find(([,item])=>item.ref===ref)
    if(!found||action!=="googleConfirm")throw Error("请选择刚下载的文件。")
    const [name,item]=found
    let client
    const file=path.join(state.folder,name)
    try{
      const current=await fs.lstat(file)
      if(!valid(current)||stamp(current)!==item.key)throw Error()
      const handle=await fs.open(file,constants.O_RDONLY|(constants.O_NOFOLLOW||0)|(constants.O_NONBLOCK||0))
      try{
        if(stamp(await handle.stat())!==item.key)throw Error()
        const buf=Buffer.alloc(current.size)
        if((await handle.read(buf)).bytesRead!==current.size||stamp(await handle.stat())!==item.key)throw Error()
        client=JSON.parse(buf.toString("utf8")).installed
        if(typeof client?.client_id!=="string"||!/^[a-z0-9_-]+\.apps\.googleusercontent\.com$/i.test(client.client_id)||
           typeof client.client_secret!=="string"||!client.client_secret.trim())throw Error()
      }finally{await handle.close()}
    }catch{throw Error("文件已变更或格式不符，请重新选择 Google 桌面应用凭据。")}
    active(id)
    session=undefined
    try{await save({client_id:client.client_id,secret:client.client_secret})}
    catch{throw Error("无法保存桌面应用凭据，请检查本地服务和系统凭据库。")}
  }
}
