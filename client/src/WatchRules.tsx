import {useState,type FormEvent} from "react"
import {Pencil,RefreshCw} from "lucide-react"
import type {Connections,Source,Update} from "./Accounts"

const names={gmail:"Gmail",calendar:"Google 日历",github:"GitHub"}
const labels={notify:"关键词 · 只提醒",semantic:"智能筛选",suggest:"整理建议",prepare:"起草邮件"}
const examples={
  gmail:"保留直接提到我、催我回复、要求确认或补充材料的邮件。过滤广告、促销、推荐和订阅简报。",
  calendar:"提醒我需要参加的会议、时间调整和临近的重要日程，忽略营销活动和公开宣讲。",
  github:"只提醒直接提到我、分配给我或邀请我评审的通知。忽略例行订阅和自动构建动态。"
}
type Mode=keyof typeof labels
export type Rule={id:string;source:Source;keyword:string;mode:Mode;interval_hours?:number;review_limit?:number
  since?:string;checked?:string;error?:string;waiting?:number}
type Props={rules:Rule[];goals:{id:string;text:string}[];c:Connections;initial?:Source;busy:boolean;update:Update;connect:()=>void}
const when=(time:string)=>new Date(time).toLocaleString(undefined,{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})

function WatchForm({sources,goals,initial,busy,update,rule,done}:Pick<Props,"goals"|"initial"|"busy"|"update">&{
  sources:Source[];rule?:Rule;done?:()=>void
}){
  const [source,setSource]=useState<Source>(rule?.source||initial||sources[0])
  const [mode,setMode]=useState<Mode>(rule?.mode||(initial?"semantic":"notify"))
  const [hours,interval]=useState(rule?.interval_hours||1)
  const [keyword,change]=useState(rule?.keyword||(initial?examples[initial]:""))
  const [lowBudget,limit]=useState(!!rule&&(rule.review_limit??5)===5)
  const semantic=mode==="semantic"
  const batches=semantic&&!lowBudget?24/hours:5
  const [saved,say]=useState(false)
  async function save(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=e.currentTarget
    const prefs={keyword:keyword.trim(),interval_hours:hours,review_limit:batches}
    const ok=rule?await update("watches/"+rule.id,prefs,"PUT"):
      await update("watches",{...prefs,source,mode,goal_id:new FormData(form).get("goal_id")||null})
    if(ok){
      if(rule)return done?.()
      form.reset();say(true);change("")
    }
  }
  return <form className="watch-form" onSubmit={save} onChange={()=>say(false)}>
    {!rule&&<div className="watch-grid">
      <label>消息来源<select value={source} onChange={e=>{
        const next=e.target.value as Source
        if(semantic&&(!keyword||keyword===examples[source]))change(examples[next])
        setSource(next)
      }}>{sources.map(k=><option key={k} value={k}>{names[k]}</option>)}</select></label>
      <label>处理方式<select value={mode} onChange={e=>{
        const next=e.target.value as Mode
        if((next==="semantic")!==semantic)change(next==="semantic"?examples[source]:"")
        setMode(next)
      }}>{(Object.keys(labels) as Mode[]).map(k=><option key={k} value={k}>{labels[k]}</option>)}</select></label>
    </div>}
    {semantic?<label>过滤原则<textarea required maxLength={500} value={keyword} onChange={e=>change(e.target.value)}
      placeholder="哪些消息需要提醒？哪些可以忽略？"/></label>:
      <label>关键词<input value={keyword} required maxLength={500} placeholder="例如，发布计划" onChange={e=>change(e.target.value)}/></label>}
    <div className="watch-grid">
      <label>检查频率<select value={hours} onChange={e=>interval(Number(e.target.value))}>
        <option value={1}>每 1 小时</option><option value={2}>每 2 小时</option>
      </select></label>
      {!rule&&<label>关联目标<select name="goal_id"><option value="">不关联目标</option>
        {goals.map(g=><option key={g.id} value={g.id}>{g.text}</option>)}</select></label>}
    </div>
    {semantic?<div className="watch-consent">
      <small>开启后，新标题、发件人或日程时间、可用摘要及关联目标会交给当前模型筛选，可能产生费用。只提醒匹配项。</small>
      <label><input type="checkbox" checked={lowBudget} onChange={e=>limit(e.target.checked)}/>限制为每 24 小时 5 批</label>
      <small>每 24 小时最多 {batches} 批，每批最多 10 条，超出后排队。没有待筛选内容时不调用模型。</small>
    </div>:mode==="notify"?<small>在本地服务匹配关键词，不调用模型。</small>:
      <small>命中的摘要和关联目标会发送给模型。每条规则每 24 小时最多生成 5 次，邮件发送需单独批准。</small>}
    <div className="row">
      {rule&&<button type="button" onClick={done} disabled={busy}>取消</button>}
      {saved&&<span role="status">已添加，可在下方立即检查。</span>}
      <button className="solid" disabled={busy||!keyword.trim()||(!rule&&!sources.includes(source))}>{rule?"保存修改":"开始关注"}</button>
    </div>
  </form>
}

export function WatchRules({rules,c,initial,goals,busy,update,connect}:Props){
  const [edit,select]=useState("")
  const sources=(Object.keys(names) as Source[]).filter(s=>s==="github"?c.github:c.google)
  return <div className="watch-rules">
    {sources.length>0?<WatchForm key={sources.join(",")} {...{sources,goals,busy,update,initial}}/>:
      <><p>先连接 Gmail、Google 日历或 GitHub，再选择要接收的消息。</p>
        <button onClick={connect} className="accent">连接应用</button></>}
    {rules.map(r=>{
      const hours=r.interval_hours||1
      const last=r.checked||r.since
      return <section key={r.id}>
        <strong>{names[r.source]} · {labels[r.mode]}</strong>
        {edit===r.id?<WatchForm {...{sources,goals,busy,update}} rule={r} done={()=>select("")}/>:
          <><p>{r.keyword}</p>
            <small>每 {hours} 小时{r.checked?" · 上次 "+when(r.checked):""}
              {last?" · 下次 "+when(new Date(Date.parse(last)+hours*3600000).toISOString()):""}</small>
            {!!r.waiting&&<p>还有 {r.waiting} 条摘要等待筛选</p>}
            {r.error&&<p role="alert">{r.error}</p>}
            <div className="row"><button disabled={busy} onClick={()=>update("watches/"+r.id+"/check")}><RefreshCw/>立即检查</button>
              <button disabled={busy} onClick={()=>select(r.id)}><Pencil/>编辑规则</button>
              <button disabled={busy} onClick={()=>update("watches/"+r.id,{},"DELETE")}>停止关注</button></div>
          </>}
      </section>
    })}
  </div>
}
