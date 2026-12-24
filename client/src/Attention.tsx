import {useState} from "react"
import {Bell,ChevronRight} from "lucide-react"
import {googleApps,type Connections,type Update} from "./Accounts"
import {DesktopAlerts} from "./Automations"

const names={gmail:"Gmail",calendar:"Google 日历",github:"GitHub"}
type Source=keyof typeof names
type Watch={source:Source;checked?:string;error?:string;paused?:boolean}
export type Preferences={attention?:{text:string;version:number};watching?:Watch[];rules:(Watch&{id:string;keyword:string})[]}

export function Attention({prefs,c,busy,update,connect}:{prefs:Preferences;c:Connections;busy:boolean;update:Update;connect:()=>void}){
  const {attention,watching=[],rules=[]}=prefs
  const [text,edit]=useState(attention?.text??"")
  const [saved,notify]=useState(false)
  const sources=(Object.keys(names) as Source[]).filter(s=>s==="github"?c.github:googleApps(c).includes(s))
  const list=sources.map(s=>names[s]).join("、")
  async function save(value:string){
    if(await update("personal/attention",{text:value,sources:value?sources:[],version:attention?.version??0},"PUT")){
      edit(value);notify(true)
    }
  }
  return <div className="attention">
    <div className="row"><strong><Bell/>消息偏好</strong><button className="accent" onClick={connect}>{list?"管理插件":"连接应用"}<ChevronRight/></button></div>
    {attention&&<>
      <label>希望我在什么情况下提醒你？
        <textarea value={text} disabled={busy} onChange={e=>{edit(e.target.value);notify(false)}} maxLength={750}
          placeholder="只提醒我需要回复的邮件、改期的会议和邀请我评审的 PR。忽略广告和自动构建通知。"/>
      </label>
      <small>{list?"保存后每 2 小时检查 "+list+"。新摘要将交给当前模型筛选，每个来源每天最多 12 批，可能消耗额度。":"可先记下偏好。连接应用后再次保存，才会开始检查。"}仅个人助理使用这段记忆。</small>
      <div className="row">
        {attention.text&&<button disabled={busy} onClick={()=>save("")}>清除并停止</button>}
        {saved&&<small role="status">已更新</small>}
        <button className="solid" disabled={busy||!text.trim()} onClick={()=>save(text.trim())}>记住偏好</button>
      </div>
      {watching.map(w=><small key={w.source}>{names[w.source]} · {w.paused?"账号已变化，重新保存后继续":w.error||
        (w.checked?"上次检查 "+new Date(w.checked).toLocaleString():"等待首次检查")}</small>)}
    </>}
    {!!rules.length&&<details><summary>旧版提醒 · {rules.length}</summary>
      <p>这些提醒仍单独运行。改用消息偏好后可停止旧提醒，避免重复。</p>
      {rules.map(r=><div key={r.id} className="row"><span>{names[r.source]} · {r.keyword}</span>
        <button disabled={busy} onClick={()=>confirm("停止这项旧提醒？")&&update("watches/"+r.id,{},"DELETE")}>停止</button></div>)}
    </details>}
    <DesktopAlerts/>
  </div>
}
