import {useEffect,useRef,useState} from "react"
import {ArrowUpRight,CheckCircle2,Cloud,Copy,ExternalLink,FolderGit2,LoaderCircle,RefreshCw} from "lucide-react"
import {api} from "./api"
import {SearchSelect} from "./Select"
import "./connections.css"

export type Settings={
  account:string;repo:string;cloud:boolean;gallery:boolean;editable:boolean;temporary:boolean;locked?:boolean
  githubOAuth?:boolean;cloudflareOAuth?:boolean;login?:string;domain?:string
}
type Provider="github"|"cloudflare"
type Status={url:string;code:string;options:{id:string;name:string}[]}
const root="publications/"
const names={github:"GitHub",cloudflare:"Cloudflare"}
const open=(provider:Provider,url:string,code:string)=>window.cook!.call({action:"publishLogin",provider,url,code})

export function PublishConnections({changed,only}:{changed?:(state:Settings)=>void;only?:Provider}){
  const [settings,set]=useState<Settings>()
  const [active,select]=useState<Provider>()
  const [manual,edit]=useState<Provider>()
  const [reply,receive]=useState<Status>()
  const [choice,choose]=useState("")
  const [notice,say]=useState("")
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const current=useRef("")
  const generation=useRef(0)
  function update(next:Settings){
    set(next)
    changed?.(next)
  }
  function stop(){
    generation.current++
    if(current.current)void api(root+"oauth/"+current.current,{},"DELETE").catch(()=>{})
    current.current=""
  }
  function reset(){
    stop();select(undefined);receive(undefined);choose("");edit(undefined);fail("");say("")
  }
  useEffect(()=>{
    api<Settings>(root+"settings").then(set).catch(()=>fail("无法读取连接，请检查本地服务。"))
    return stop
  },[])
  async function run(fn:()=>Promise<void>){
    fail("");say("");wait(true)
    try{await fn()}catch(e){fail(e instanceof Error?e.message:"连接失败，请重试。")}
    finally{wait(false)}
  }
  async function start(provider:Provider,reuse=false){
    reset()
    select(provider)
    const id=generation.current
    let opened=false
    try{
      const {attempt}=await api<{attempt:string}>(root+"oauth/"+provider+(provider==="github"?"?shared=true"+(reuse?"&reuse=true":""):reuse?"?reuse=true":""),{})
      if(generation.current!==id){void api(root+"oauth/"+attempt,{},"DELETE").catch(()=>{});return}
      current.current=attempt
      while(id===generation.current){
        const result=await api<Status>(root+"oauth/"+attempt)
        if(id!==generation.current)return
        receive(result)
        if(result.options.length){
          const previous=provider==="github"?settings?.repo:settings?.account
          const found=result.options.find(o=>o.id===previous)
          choose(found?.id||result.options.find(o=>o.id==="@notifications")?.id||(result.options.length===1?result.options[0].id:""))
          return
        }
        if(result.url&&!opened){
          opened=true
          void open(provider,result.url,result.code).catch(()=>{if(id===generation.current)fail("请点击下方链接打开授权页。")})
        }
        await new Promise(resolve=>setTimeout(resolve,1100))
      }
    }catch(e){
      if(id!==generation.current)return
      reset()
      fail(e instanceof Error?e.message:"连接中断，请重试。")
    }
  }
  function bind(provider:Provider,body:object){
    void run(async()=>{
      const state=await api<Settings>(root+"connections/"+provider,body,"PUT")
      current.current=""
      reset();update(state)
      say(provider==="github"&&!state.gallery?"GitHub 通知已连接，可随时选择仓库。":names[provider]+" 已连接，发布目标已保存。")
    })
  }
  const readonly=!settings?.editable||!!settings.locked
  return <div className="publish-connections">
    {!only&&<p>发布前请检查作品文件和发布目标。</p>}
    {settings?.locked?<p role="alert">请解锁系统凭据库并重启。</p>:settings&&!settings.editable&&<p>当前连接由环境变量管理。</p>}
    {settings&&(["cloudflare","github"] as const).filter(p=>!only||only===p).map(provider=>{
      const gh=provider==="github",name=names[provider],connected=gh?settings.gallery||settings.githubOAuth:settings.cloud
      const oauth=gh?settings.githubOAuth:settings.cloudflareOAuth
      const target=gh?settings.repo:settings.account
      const label=gh?"作品展仓库":"发布账号"
      const action=root+"connections/"+provider
      const locked=readonly||busy||!!active||!!manual
      return <div className="binding" key={provider}>
        <div className="binding-head">
          <span className={gh?"git":"workers"}>{gh?<FolderGit2/>:<Cloud/>}</span>
          <div><strong>{name}</strong><small>{gh?"读通知 · 可选作品展仓库":"发布网站、游戏和演示文稿"}</small></div>
          {connected?<span className="binding-ok"><CheckCircle2/>已连接</span>:
            <button className="solid" disabled={locked} onClick={()=>void start(provider)}>连接 {name}<ArrowUpRight/></button>}
        </div>
        {connected&&<div className="binding-target">
          <b>{gh?target||"仅通知":settings.domain||target}</b>
          <small>{gh?settings.login&&"@"+settings.login:settings.domain&&target} · {oauth?"OAuth":"令牌"}</small>
        </div>}
        {!active&&manual!==provider&&<>
          {connected&&<div className="binding-tools">
            <button disabled={locked} onClick={()=>void run(async()=>{
              const result=await api<{label:string}>(action+"/check",{})
              say(name+" 连接正常 · "+result.label)
            })}><RefreshCw/>检测连接</button>
            {oauth&&<button disabled={locked} onClick={()=>void start(provider,true)}>{gh?target?"切换仓库":"选择仓库":"切换目标"}</button>}
            <button disabled={locked} onClick={()=>void start(provider)}>重新授权</button>
            <button disabled={locked} onClick={()=>{
              if(confirm("仅在本机断开 "+name+"？已发布的作品保持在线。撤销授权需前往平台设置。"))
                void run(async()=>{update(await api<Settings>(action,{},"DELETE"));say(name+" 已在本机断开。")})
            }}>断开</button>
          </div>}
          {!readonly&&<div className="binding-note">
            <small>{gh?"登录会切换 GitHub CLI 当前账号并请求仓库、组织读取和 Gist 权限。一次性设备码将自动复制，粘贴到 GitHub 即可。":
              "Wrangler 会请求查看账号和编辑 Workers 脚本的权限。"}</small>
            <button disabled={locked} onClick={()=>{reset();edit(provider)}}>手动配置 {name}</button>
          </div>}
        </>}
        {manual===provider&&<form onSubmit={e=>{
          e.preventDefault()
          const data=new FormData(e.currentTarget)
          bind(provider,{destination:String(data.get("destination")).trim(),token:data.get("token")})
        }}>
          <label>{gh?"GitHub 仓库":"Account ID"}<input required name="destination" defaultValue={target}
            placeholder={gh?"owner/repo":"32 位账号 ID"}/></label>
          <label>{gh?"仓库发布令牌":"Workers 编辑令牌"}<input required autoComplete="off" type="password" name="token"/></label>
          <div className="row"><button type="button" disabled={busy} onClick={reset}>取消</button>
            <button className="solid" disabled={busy}>验证并保存</button></div>
        </form>}
        {active===provider&&<div className="approve">
          {reply?.options.length?<>
            <small>{gh?"授权成功。只看通知可跳过仓库，收录作品时再选。":"授权成功，请确认发布账号。"}</small>
            <SearchSelect label={label} value={choice} choose={choose} disabled={busy}
              options={reply.options.map(o=>({value:o.id,label:o.name}))}/>
          </>:<>
            <div role="status" className="row"><LoaderCircle/>{reply?.url?"请在官方页面确认授权":"正在准备连接…"}</div>
            {reply?.url&&<>
              <small>{gh?"请在 GitHub 粘贴设备码并确认，授权完成后自动返回。":"请在 Cloudflare 核对授权，本页会自动更新。"}</small>
              <div className="binding-tools"><button aria-label="复制设备码" onClick={()=>{
                navigator.clipboard.writeText(reply.code).then(()=>say("已复制设备码。")).catch(()=>fail("请手动复制设备码。"))
              }}><code>{reply.code}</code><Copy/></button>
              <button onClick={()=>void open(provider,reply.url,reply.code).catch(()=>fail("打开系统浏览器失败。"))}>打开授权页<ExternalLink/></button></div>
            </>}
          </>}
          <div className="row"><button disabled={busy} onClick={reset}>取消</button>
            {!!reply?.options.length&&<button className="solid" disabled={!choice||busy}
              onClick={()=>bind(provider,{destination:choice,attempt:current.current})}>确认绑定</button>}</div>
        </div>}
      </div>
    })}
    {busy&&<p role="status">正在检查连接…</p>}
    {error&&<p role="alert">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
    {settings&&<small>{settings.temporary?"系统凭据库不可用，连接仅在本次进程中有效。":"授权信息优先保存在系统凭据库中。"}</small>}
  </div>
}
