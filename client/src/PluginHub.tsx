import {useEffect,useState, type ReactNode} from "react"
import {ArrowLeft,ArrowUpRight,Check,ChevronRight,Cloud,Ellipsis,Github,ListFilter,Plus,Search} from "lucide-react"
import {api} from "./api"
import {GoogleConnector,LegacyGitHub,googleApps,type Connections} from "./Accounts"
import {PublishConnections,type Settings} from "./PublishConnections"
import "./plugins.css"

const apps={
  gmail:["Gmail","搜索邮件、查看发件人和摘要","找出最近三天需要我回复的邮件，列出原因和原文链接。"],
  calendar:["Google Calendar","查看日程、检查会议冲突","检查未来一周的日程，列出时间冲突和需要准备的会议。"],
  github:["GitHub","查看通知、Issue 和 PR，收录作品","看看 GitHub 通知中有哪些评审请求需要我处理。"],
  cloudflare:["Cloudflare","发布网站、游戏和演示文稿","把当前作品打包，展示发布到 Cloudflare 前的预览。"],
  drive:["Google Drive","按文件名检索云端硬盘","在 Google Drive 里找最近修改的周报，给我文件链接。"],
  tasks:["Google Tasks","查看默认清单中的待办事项","整理 Google Tasks 中未完成的事项，按到期时间排列。"]
}
type Id=keyof typeof apps
type Mode="apps"|"skills"|"manage"
const ids=Object.keys(apps) as Id[]
const empty:Connections={google:false,github:false,oauth:false,recipients:[]}

function AppMark({id}:{id:Id}){
  const icon={
    gmail:<svg viewBox="0 0 32 28" fill="none" strokeWidth="4.5"><path stroke="#4285f4" d="M4 26V7"/>
      <path stroke="#34a853" d="M28 26V7"/><path stroke="#ea4335" d="M3 5L16 15L29 5"/>
      <path stroke="#c5221f" d="M4 12V5l5 4"/><path stroke="#fbbc04" d="M28 12V5l-5 4"/></svg>,
    calendar:<span className="day-mark">31</span>,
    github:<Github fill="currentColor"/>,cloudflare:<Cloud fill="currentColor"/>,
    drive:<svg viewBox="0 0 36 32" stroke="none"><path fill="#fbbc04" d="M13 2h10l13 22H26z"/>
      <path fill="#34a853" d="M13 2L0 24l5 7 13-21z"/><path fill="#4285f4" d="M10 23h26l-5 8H5z"/>
      <path fill="#1967d2" d="M26 23h10l-5 8z"/><path fill="#188038" d="M0 23h10l-5 8z"/></svg>,
    tasks:<Check/>
  }
  return <span aria-hidden="true" className={"app-icon "+id}>{icon[id]}</span>
}

type Props={
  extensions?:(mode:"skills"|"manage")=>ReactNode
  preferences:()=>void
  useExample:(task:string)=>void
  utilities:ReactNode
}
export function PluginHub({extensions,preferences,useExample,utilities}:Props){
  const [mode,setMode]=useState<Mode>("apps")
  const [selected,select]=useState<Id>()
  const [filter,toggle]=useState(false)
  const [query,search]=useState("")
  const [c,receive]=useState<Connections>(empty)
  const [p,pub]=useState<Settings>()
  const [error,warn]=useState("")
  async function reload(){
    try{
      const status=await api<Connections>("connections")
      if(typeof status.google==="boolean")receive(status)
      warn("")
    }catch{warn("未能读取账号状态，请检查连接。")}
  }
  useEffect(()=>{
    void reload()
    if(window.cook)void api<Settings>("publications/settings").then(pub).catch(()=>warn("未能读取发布账号。"))
  },[])
  const connected=(id:Id)=>id==="github"?!!(c.github||p?.githubOAuth||p?.gallery):
    id==="cloudflare"?!!p?.cloud:googleApps(c).includes(id)
  const choices=ids.filter(id=>(!filter||connected(id))&&
    [id,...apps[id],id==="calendar"?"日历":id==="drive"?"云盘":id==="gmail"?"邮箱":""].join(" ").toLowerCase().includes(query.trim().toLowerCase()))
  const selectedGoogle=selected&&selected!=="github"&&selected!=="cloudflare"?selected:undefined
  return <div className="plugin-hub">
    {selected?<div className="app-detail">
      <button className="hub-back" onClick={()=>{select(undefined);void reload()}}><ArrowLeft/>全部插件</button>
      <div className="app-identity"><AppMark id={selected}/><div><strong>{apps[selected][0]}</strong><small>{apps[selected][1]}</small></div></div>
      {selectedGoogle&&<GoogleConnector id={selectedGoogle} c={c} reload={reload}/>}
      {selected==="github"&&<LegacyGitHub c={c} reload={reload}/>}
      {(selected==="cloudflare"||selected==="github")&&(window.cook?
        <PublishConnections only={selected} changed={next=>{pub(next);void reload()}}/>:
        <small>{connected(selected)?"由服务端管理，已连接。":"请在服务端或本机工作台连接此应用。"}</small>)}
      {c.locked&&<small role="alert">请先解锁系统凭据库并重启。</small>}
      {c.temporary&&<small>凭据库不可用，重启后需重新连接。</small>}
      {connected(selected)&&<>
        <button className="try-app" onClick={()=>useExample(apps[selected][2])}>
          <span><small>放入输入框</small>{apps[selected][2]}</span><ArrowUpRight/>
        </button>
        {["github","gmail","calendar"].includes(selected)&&<button className="accent" onClick={preferences}>个人助理的消息偏好<ChevronRight/></button>}
      </>}
    </div>:<>
      <div className="hub-top">
        <div role="group" aria-label="插件分类">
          <button aria-pressed={mode==="apps"} onClick={()=>setMode("apps")}>插件</button>
          {extensions&&<button aria-pressed={mode==="skills"} onClick={()=>setMode("skills")}>技能</button>}
        </div>
        <div>
          {mode==="apps"&&<button aria-label="只看已连接" title="只看已连接" aria-pressed={filter} onClick={()=>toggle(!filter)}><ListFilter/></button>}
          <button aria-pressed={mode==="manage"} onClick={()=>setMode("manage")}>管理<ChevronRight/></button>
        </div>
      </div>
      {mode==="apps"?<>
        <div className="hub-search"><Search/><input type="search" value={query} placeholder="搜索插件" aria-label="搜索插件" onChange={e=>search(e.target.value)}/></div>
        <div className="row hub-heading"><strong>{filter?"已连接":"常用应用"}</strong>
          <small>普通对话与个人助理共享</small></div>
        <div className="app-grid">{choices.map(id=><button key={id} aria-label={apps[id][0]} onClick={()=>select(id)}>
          <AppMark id={id}/><span className="app-info"><b>{apps[id][0]}</b><small>{apps[id][1]}</small></span>
          {connected(id)?<span className="active-app" title="已连接"><Check/><Ellipsis/></span>:<Plus/>}
        </button>)}</div>
        {!choices.length&&<p>{filter?"没有符合条件的已连接应用。":"没有匹配的应用。"}</p>}
        <div className="hub-foot"><small>连接后可以在对话中使用。定期检查只在保存消息偏好后开启。</small>
          <button className="accent" onClick={preferences}>消息偏好<ChevronRight/></button></div>
      </>:mode==="skills"?extensions?.("skills"):<>
        <div className="hub-tools">{utilities}</div>
        {extensions&&<><h3>自定义插件</h3>
          <p>技能提供任务步骤，插件包可以组合技能和工具。要接入外部工具服务，请在高级选项中选择 MCP。</p>
          {extensions("manage")}</>}
      </>}
    </>}
    {error&&<p role="alert">{error}</p>}
  </div>
}
