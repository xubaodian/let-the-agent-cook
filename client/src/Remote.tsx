import {useEffect,useState,type FormEvent} from "react"
import {ArrowUpRight,Cloud,Link2,Unplug} from "lucide-react"
import {call,desktop} from "./Setup"

type Status={address:string;available:boolean;remembered:boolean;saved:boolean}
type Badge={connected:boolean;offline?:boolean;unread?:number}

export function RemoteButton({configure}:{configure:()=>void}){
  const [state,show]=useState<Badge>()
  useEffect(()=>{
    const refresh=()=>call<Badge>("remoteBadge").then(show).catch(()=>show(undefined))
    refresh()
    const id=setInterval(refresh,60000)
    window.addEventListener("focus",refresh)
    window.addEventListener("remoteChanged",refresh)
    return ()=>{
      clearInterval(id)
      window.removeEventListener("focus",refresh)
      window.removeEventListener("remoteChanged",refresh)
    }
  },[])
  return <button onClick={()=>state?.connected&&!state.offline?call("remoteOpen").catch(configure):configure()}>
    <Cloud/>远程助理 {state?.offline?"· 离线":state?.unread?<em>{state.unread}</em>:null}</button>
}

export function RemoteSettings(){
  const [state,show]=useState<Status>()
  const [pending,lock]=useState(false)
  const [error,warn]=useState("")
  const [editing,edit]=useState(false)
  async function run(action:string,params?:object){
    lock(true);warn("")
    try{
      const value=await call<Status>(action,params)
      if(value)show(value)
      edit(false)
      window.dispatchEvent(new Event("remoteChanged"))
    }catch(e){warn((e as Error).message)}finally{lock(false)}
  }
  useEffect(()=>{if(desktop)run("remoteStatus")},[])
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    run("remoteConnect",{address:form.get("address"),token:form.get("token"),remember:form.has("remember")})
  }
  return <section className="pairing">
    <p>让服务器持续检查邮件、日历和定时任务。关掉电脑后仍会运行，回到桌面可查看提醒并审批。</p>
    {state?.address&&!editing?<div>
      <strong>{state.address}</strong>
      <p>{state.remembered?"凭据已加密保存在本机":"仅本次连接"}</p>
      <div className="row">
        <button className="solid" disabled={pending} onClick={()=>run("remoteOpen")}>打开远程工作台 <ArrowUpRight/></button>
        <button disabled={pending} onClick={()=>edit(true)}>更换服务</button>
      </div>
    </div>:state&&<form onSubmit={submit}>
      <label>服务器地址<input type="url" name="address" placeholder="https://cook.example.com" defaultValue={state.address} required/></label>
      <label>服务令牌<input name="token" type="password" placeholder="由服务部署者提供" autoComplete="off" required/></label>
      {state.available?<label><input type="checkbox" name="remember" defaultChecked/> 用系统密钥库记住连接</label>:<small>本机密钥库不可用，关闭应用后需重新连接。</small>}
      <button className="solid" disabled={pending}><Link2/>{pending?"正在验证…":"验证并连接"}</button>
    </form>}
    {error&&<div role="alert">{error}</div>}
    {(state?.saved||state?.address)&&<button disabled={pending} onClick={()=>run("remoteForget")}><Unplug/>断开并移除本机凭据</button>}
    <p>远程窗口使用独立的会话、密钥和文件。只上传你在该窗口选择的附件。断开连接后服务器会继续运行。</p>
    <a target="_blank" rel="noreferrer" href="https://github.com/xubaodian/let-the-agent-cook/tree/main/deploy">部署自己的服务 ↗</a>
  </section>
}

type Background={background:boolean;login:boolean;packaged:boolean}
export function AssistantLocation({configure}:{configure:()=>void}){
  const [state,update]=useState<Background>()
  const [error,warn]=useState("")
  const [busy,lock]=useState(false)
  async function change(params:Partial<Background>={}){
    lock(true);warn("")
    try{update(await call<Background>("background",params))}
    catch(e){warn((e as Error).message)}finally{lock(false)}
  }
  useEffect(()=>{change()},[])
  return <div className="location-card">
    <div className="row"><strong><i/> 本机运行</strong><RemoteButton configure={configure}/></div>
    <p>{state?.background?"关窗后可从系统托盘恢复。":"关闭主窗口将停止本机助理。"}休眠或关机时暂停，恢复后每个过期计划补跑一次。</p>
    {state&&<div className="row">
      <label><input type="checkbox" disabled={busy} checked={state.background}
        onChange={e=>change({background:e.target.checked})}/>关闭窗口后保持运行</label>
      {state.packaged&&<label><input type="checkbox" disabled={busy} checked={state.login}
        onChange={e=>change({login:e.target.checked})}/>登录时启动</label>}
    </div>}
    {error&&<p role="alert">{error}</p>}
  </div>
}
