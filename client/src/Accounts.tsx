import {useEffect,useRef,useState,type FormEvent} from "react"
import {ArrowUpRight,CalendarDays,CheckCircle2,ExternalLink,GitBranch,Mail,RefreshCw,Upload} from "lucide-react"
import {api} from "./api"
import {DesktopAlerts} from "./Automations"
import "./accounts.css"

export type Connections={
  local?:boolean;manageGoogle?:boolean;manageGitHub?:boolean;temporary?:boolean;locked?:boolean
  google:boolean;oauth:boolean;github:boolean;recipients:string[]
}
export type Source="gmail"|"calendar"|"github"
export type Update=(path:string,body?:unknown,method?:string)=>Promise<boolean>
type Props={c:Connections;reload:()=>Promise<void>;update:Update;busy:boolean;start:(source:Source)=>void}

function GoogleSetup({busy,save}:{busy:boolean;save:(id:string,secret:string)=>Promise<void>}){
  const file=useRef<HTMLInputElement>(null)
  const [error,warn]=useState("")
  async function upload(input:HTMLInputElement){
    const f=input.files?.[0]
    input.value=""
    if(!f)return
    warn("")
    try{
      if(f.size>64*1024)throw Error()
      const client=JSON.parse(await f.text())?.installed
      if(typeof client?.client_id!=="string"||!client.client_id||typeof client.client_secret!=="string"||!client.client_secret)throw Error()
      await save(client.client_id,client.client_secret)
    }catch{warn("请选择 Google Cloud 下载的“桌面应用”凭据 JSON，或手动填写。")}
  }
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    e.currentTarget.reset()
    warn("")
    void save(String(form.get("client_id")).trim(),String(form.get("secret")).trim())
  }
  return <div className="oauth-steps">
    <ol>
      <li>在同一个 Google Cloud 项目中启用 <a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/apis/library/gmail.googleapis.com">Gmail API</a> 和 <a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/apis/library/calendar-json.googleapis.com">Calendar API</a>。</li>
      <li>配置<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/audience">授权受众</a>，测试期间添加自己的账号。创建<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/clients">桌面应用客户端</a>，下载 JSON。</li>
      <li>导入凭据后，在浏览器选择 Google 账号并同意授权。</li>
    </ol>
    <input ref={file} hidden type="file" accept=".json,application/json" aria-label="Google 桌面应用凭据" onChange={e=>void upload(e.currentTarget)}/>
    <button className="solid" disabled={busy} onClick={()=>file.current?.click()}><Upload/>导入 JSON 并继续</button>
    {error&&<p role="alert">{error}</p>}
    <details><summary>手动填写客户端 ID 和密钥</summary>
      <form onSubmit={submit}>
        <label>客户端 ID<input name="client_id" required autoComplete="off"/></label>
        <label>客户端密钥<input type="password" name="secret" required autoComplete="off"/></label>
        <button className="solid" disabled={busy}>保存并准备授权</button>
      </form>
    </details>
  </div>
}

export function AccountSources({c,reload,update,busy,start}:Props){
  const [setup,configure]=useState(false)
  const [auth,link]=useState("")
  const [error,warn]=useState("")
  const [opening,wait]=useState(false)
  const blocked=busy||opening||!!c.locked
  const refresh=useRef(reload)
  refresh.current=reload
  useEffect(()=>{
    if(c.google||!c.oauth){link("");return}
    if(!auth)return
    const check=()=>void refresh.current()
    const interval=setInterval(check,3000)
    const expiry=setTimeout(()=>{link("");warn("链接已过期，请重新发起授权。")},600000)
    window.addEventListener("focus",check)
    return ()=>{clearInterval(interval);clearTimeout(expiry);window.removeEventListener("focus",check)}
  },[auth,c.google,c.oauth])

  async function authorize(){
    wait(true);warn("");link("")
    try{
      const {url}=await api<{url:string}>("connections/google",{})
      const target=new URL(url)
      if(target.origin!=="https://accounts.google.com"||target.pathname!=="/o/oauth2/v2/auth"||
         target.username||target.password)throw Error("Google 授权链接无效。")
      link(target.href)
      if(window.cook)window.open(target.href,"_blank","noopener,noreferrer")
    }catch(e){warn(String(e))}finally{wait(false)}
  }
  async function save(id:string,secret:string){
    if(await update("connections/google/client",{client_id:id,secret},"PUT"))await authorize()
  }
  async function disconnect(){
    if(!confirm("断开 Gmail 和 Google 日历？两者共用授权。更换账号前请停止旧规则。"))return
    if(await update("connections/google",{},"DELETE")){configure(false);link("");warn("")}
  }

  return <div className="account-sources">
    <div className="row account-help">
      <span>连接后，只有添加了关注规则的来源才会定期检查。</span>
      <button disabled={busy} onClick={reload}><RefreshCw/>刷新状态</button>
    </div>
    <div className="binding">
      <div className="binding-head">
        <span className="google-mail"><Mail/></span>
        <div><strong>Gmail 和 Google 日历</strong><small>共用一次 Google 授权</small></div>
        {c.google?<span className="binding-ok"><CheckCircle2/>已连接</span>:
          c.oauth?<button className="solid" disabled={blocked} onClick={authorize}>{auth?"重新生成链接":"连接 Google"}<ArrowUpRight/></button>:
          c.manageGoogle?<button className="solid" disabled={blocked} onClick={()=>configure(!setup)} aria-expanded={setup}>
            {setup?"收起步骤":"连接 Google"}</button>:<small>未配置</small>}
      </div>
      <div className="source-row"><Mail/><div><strong>Gmail</strong><small>发件人、主题和可用摘要</small></div>
        {c.google?<button className="accent" onClick={()=>start("gmail")}>筛选邮件</button>:<small>{c.recipients.length?"可审批发送":"只读"}</small>}</div>
      <div className="source-row"><CalendarDays/><div><strong>Google 日历</strong><small>主日历未来 24 小时的日程</small></div>
        {c.google?<button className="accent" onClick={()=>start("calendar")}>筛选日程</button>:<small>只读</small>}</div>
      {c.recipients.length>0&&<small>服务另有邮件发送权限，每封邮件都需要你批准。</small>}
      {c.google?<div className="binding-tools">
        <small>{c.oauth?"在 Google 账号中可以撤销授权。":"授权由服务端管理。"}</small>
        {c.oauth&&<button disabled={blocked} onClick={disconnect}>断开 Google</button>}
      </div>:c.oauth?<div className="binding-tools">
        {auth&&<><a href={auth} target="_blank" rel="noreferrer">打开 Google 授权页面 <ExternalLink/></a>
          <small role="status">等待授权，完成后自动更新。</small></>}
        {c.manageGoogle&&<button disabled={blocked} onClick={async()=>{
          if(await update("connections/google",{},"DELETE")){link("");warn("");configure(true)}
        }}>更换客户端配置</button>}
      </div>:c.manageGoogle?setup&&<GoogleSetup busy={blocked} save={save}/>:
        <small>请在服务端配置 Google OAuth 客户端与回调。<a href="https://github.com/xubaodian/let-the-agent-cook/blob/main/agent/docs/personal.md" target="_blank" rel="noreferrer">查看连接步骤</a></small>}
      {error&&<p role="alert">{error}</p>}
    </div>
    <div className="binding">
      <div className="binding-head">
        <span className="git"><GitBranch/></span>
        <div><strong>GitHub · {c.github?"已连接":"未连接"}</strong><small>只读通知，和作品发布分开授权</small></div>
        {c.github&&<button className="accent" onClick={()=>start("github")}>筛选通知</button>}
      </div>
      {c.manageGitHub?c.github?<div className="binding-tools">
        <button disabled={blocked} onClick={()=>confirm("断开 GitHub 通知？作品发布授权不受影响。")&&update("connections/github",{},"DELETE")}>断开 GitHub</button>
      </div>:<form onSubmit={e=>{
        e.preventDefault()
        const token=new FormData(e.currentTarget).get("token")
        e.currentTarget.reset()
        void update("connections/github",{token},"PUT")
      }}>
        <div className="account-token"><label>GitHub Token<input name="token" type="password" autoComplete="off" required placeholder="需有读取通知的权限"/></label>
          <button className="solid" disabled={blocked}>验证并连接 GitHub</button></div>
        <small><a target="_blank" rel="noreferrer" href="https://github.com/settings/tokens">创建访问令牌 <ExternalLink/></a>请授予通知读取权限。</small>
      </form>:<small>由服务端的 AGENT_COOK_GITHUB_TOKEN 管理。</small>}
    </div>
    <DesktopAlerts/>
    {c.local&&<small role={c.locked?"alert":undefined}>{c.locked?"系统凭据库已锁定，请解锁后重启。":c.temporary?"本次凭据仅在当前进程有效，重启后需重新连接。":"凭据优先保存到系统凭据库。更换账号前请先停止对应的关注规则。"}</small>}
  </div>
}
