import {useEffect,useRef,useState} from "react"
import {ArrowUpRight,CheckCircle2,ExternalLink,LoaderCircle,Upload} from "lucide-react"
import {call} from "./Setup"
import {api} from "./api"
import "./accounts.css"

export type GoogleId="gmail"|"calendar"|"drive"|"tasks"
export type Connections={
  local?:boolean;manageGoogle?:boolean;manageGitHub?:boolean;temporary?:boolean;locked?:boolean
  google:boolean;oauth:boolean;github:boolean;recipients:string[]
  googleSources?:GoogleId[];googleAccount?:string;githubShared?:boolean;githubLogin?:string
}
export type Update=(path:string,body?:unknown,method?:string)=>Promise<boolean>
export const googleApps=(c:Connections):GoogleId[]=>c.googleSources??(c.google?["gmail","calendar"]:[])
const services={gmail:"gmail",calendar:"calendar-json",drive:"drive",tasks:"tasks"}

export function GoogleConnector({id,c,reload}:{id:GoogleId;c:Connections;reload:()=>Promise<void>}){
  const file=useRef<HTMLInputElement>(null)
  const [error,warn]=useState("")
  const [auth,link]=useState("")
  const [busy,wait]=useState(false)
  const [scan,watch]=useState("")
  const [files,found]=useState<{ref:string;name:string}[]>([])
  useEffect(()=>{
    if(!scan)return
    let active=true
    let timer:ReturnType<typeof setTimeout>
    async function check(){
      try{
        const list=await call<{ref:string;name:string}[]>("googleCheck",{id:scan})
        if(active){found(list);timer=setTimeout(check,1800)}
      }catch(e){if(active){watch("");warn((e as Error).message)}}
    }
    void check()
    return ()=>{active=false;clearTimeout(timer);void call("googleStop",{id:scan}).catch(()=>{})}
  },[scan])
  async function quick(){
    warn("");wait(true);found([])
    try{watch(await call<string>("googleStart"))}
    catch(e){warn((e as Error).message)}finally{wait(false)}
  }
  const linked=googleApps(c).includes(id)
  const refresh=useRef(reload)
  refresh.current=reload
  useEffect(()=>{
    if(linked){link("");return}
    if(!auth)return
    const check=()=>void refresh.current()
    const interval=setInterval(check,3000)
    const expiry=setTimeout(()=>{link("");warn("授权已过期，请重试。")},600000)
    window.addEventListener("focus",check)
    return ()=>{clearInterval(interval);clearTimeout(expiry);window.removeEventListener("focus",check)}
  },[auth,linked])
  async function authorize(input?:File,ref?:string){
    warn("");link("");wait(true)
    try{
      if(ref){
        try{await call("googleConfirm",{id:scan,ref})}finally{watch("")}
        await reload()
      }
      if(input){
        watch("")
        let app
        try{
          if(input.size>65536)throw Error()
          app=JSON.parse(await input.text())?.installed
          if(!app?.client_id||!app?.client_secret||typeof app.client_id!=="string"||typeof app.client_secret!=="string")throw Error()
        }catch{throw Error("请选择 Google Cloud 下载的桌面应用凭据 JSON。")}
        await api("connections/google/client",{client_id:app.client_id,secret:app.client_secret},"PUT")
        await reload()
      }
      const {url}=await api<{url:string}>("connections/google?source="+id,{})
      const target=new URL(url)
      if(target.origin!=="https://accounts.google.com"||target.pathname!=="/o/oauth2/v2/auth"||
        target.username||target.password)throw Error("Google 授权链接无效。")
      link(target.href)
      window.open(target.href,"_blank","noopener,noreferrer")
    }catch(e){warn(String(e))}finally{wait(false)}
  }
  async function disconnect(){
    if(!confirm("已连接的 Google 应用共用一个账号。要全部断开并暂停消息检查吗？"))return
    wait(true);warn("")
    try{await api("connections/google",{},"DELETE");link("");await reload()}
    catch(e){warn(String(e))}finally{wait(false)}
  }
  const blocked=busy||!!c.locked
  return <div className="account-sources">
    {c.googleAccount&&<b>{c.googleAccount}</b>}
    {linked?<div className="row">
      <span className="binding-ok"><CheckCircle2/>已连接</span>
      {c.oauth&&<button disabled={blocked} onClick={disconnect}>断开 Google 账号</button>}
    </div>:c.oauth&&(c.manageGoogle||id==="gmail"||id==="calendar")?
      <button className="solid" disabled={blocked} onClick={()=>authorize()}>{auth?"重新授权":"连接 Google"}<ArrowUpRight/></button>:
      c.manageGoogle?<div className="oauth-steps">
        {window.cook&&c.local?<div className="quick-google">
          <strong>{scan?"在 Google 页面创建桌面客户端":"通过 Google 个人模式快速连接"}</strong>
          <span>选择或创建个人项目，点击「Create Client」并下载凭据。只需设置一次，无需复制任何密钥。</span>
          {!scan?<><button className="solid" disabled={blocked} onClick={quick}>打开 Google 并检测下载<ArrowUpRight/></button>
            <small>仅在接下来 10 分钟内检测下载目录中的新凭据文件，确认后才读取。</small></>:
            <><small role="status">{files.length?"确认要使用的文件":"等待下载，完成后会在这里显示文件名。"}</small>
              {files.map(item=><div className="google-file" key={item.ref}>
                <span>{item.name}</span>
                <button disabled={blocked} className="solid" onClick={()=>authorize(undefined,item.ref)}>确认并授权</button>
              </div>)}
              <button className="accent" disabled={blocked} onClick={()=>watch("")}>停止检测</button></>}
        </div>:<strong>选择 Google 桌面应用凭据，仅需一次</strong>}
        <input ref={file} hidden type="file" accept=".json,application/json" aria-label="Google 桌面应用凭据"
          onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)void authorize(f)}}/>
        <button className="accent" disabled={blocked} onClick={()=>file.current?.click()}><Upload/>已有凭据，手动选择文件</button>
        <details><summary>组织账号或手动设置</summary>
          <ol>
            <li>在自己的 Google Cloud 项目中<a target="_blank" rel="noreferrer"
              href={"https://console.cloud.google.com/apis/library/"+services[id]+".googleapis.com"}>启用对应 API</a>。</li>
            <li>设置<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/audience">授权受众</a>，测试期间添加自己的账号。</li>
            <li>创建<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/clients">桌面应用客户端</a>，下载 JSON。</li>
          </ol>
        </details>
      </div>:<small>请由运行服务的所有者启用此连接。</small>}
    {auth&&!linked&&<div className="row"><span role="status"><LoaderCircle/>等待授权，完成后自动更新</span>
      <a href={auth} target="_blank" rel="noreferrer">重新打开 <ExternalLink/></a></div>}
    {id==="tasks"&&c.manageGoogle&&!linked&&<small>若 Google 提示 Tasks API 未启用，可在<a target="_blank" rel="noreferrer"
      href="https://console.cloud.google.com/apis/library/tasks.googleapis.com">项目中启用</a>。</small>}
    {c.oauth&&!c.google&&c.manageGoogle&&!auth&&<button disabled={blocked} onClick={disconnect}>更换桌面应用凭据</button>}
    {!!googleApps(c).length&&<small>Google 应用共用账号。新增应用会在原权限上申请本次所需权限。</small>}
    {error&&<p role="alert">{error}</p>}
  </div>
}

export function LegacyGitHub({c,reload}:{c:Connections;reload:()=>Promise<void>}){
  const [error,warn]=useState("")
  if(!c.manageGitHub||!c.github||c.githubShared)return null
  return <div className="binding">
    <b>通知正在使用原有令牌</b>
    <small>断开旧令牌后，通知将使用已授权的 GitHub 登录。已选择的发布仓库保持不变。</small>
    <button disabled={c.locked} onClick={async()=>{
      if(!confirm("断开通知令牌？"))return
      try{await api("connections/github",{},"DELETE");await reload()}catch(e){warn(String(e))}
    }}>断开旧令牌</button>
    {error&&<p role="alert">{error}</p>}
  </div>
}
