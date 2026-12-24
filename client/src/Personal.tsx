import {AccountSources,type Connections,type Source} from "./Accounts"
import {WatchRules,type Rule} from "./WatchRules"
import {PublishConnections} from "./PublishConnections"
import {Memories} from "./Memories"
import {useEffect,useState,type FormEvent,type ReactNode} from "react"
import {ExternalLink,Check,MailCheck} from "lucide-react"
import {api,type Project} from "./api"

type Goal={id:string;text:string;project_id:string|null;deadline?:string}
type Item={reminder?:string;id:string;mode:string;title:string;detail:string;link:string;text?:string;session_id?:string;closed:number;follow_at?:string}
type Draft={id:string;item:string;recipient:string;subject:string;body:string;expires:string;status:string;digest:string}
type Dashboard={learning?:boolean;memories?:Goal[];goals:Goal[];rules:Rule[];items:Item[];drafts:Draft[];
  connections:Connections}
const states:Record<string,string>={pending:"待批准",sent:"已发送",sending:"发送中",unknown:"结果未知，请核对发件箱",rejected:"已拒绝",expired:"已过期"}
const when=(t?:string)=>t?new Date(t).toLocaleString():""
const tabs={follow:"待跟进",goals:"目标",watches:"关注规则",approval:"审批",accounts:"连接",memory:"记忆"}
type Tab=keyof typeof tabs|"publishing"|"services"

type Props={projects:Project[];visit:(id:string)=>Promise<void>;center?:"accounts"|"publishing";services?:ReactNode}
export function Personal({projects,visit,center,services}:Props){
  const [data,display]=useState<Dashboard>()
  const [tab,select]=useState<Tab>(center||"follow")
  const [source,start]=useState<Source>()
  function navigate(index:Tab,initial?:Source){
    select(index);start(initial);warn("")
  }
  const [error,warn]=useState("")
  const [busy,lock]=useState(false)
  async function load(){
    try{display(await api<Dashboard>("personal"))}catch(e){warn(String(e))}
  }
  useEffect(()=>{
    if(tab==="publishing"||tab==="services")return
    void load()
    const id=setInterval(load,15000)
    return ()=>clearInterval(id)
  },[tab])
  async function update(path:string,body:unknown={},method="POST"){
    if(busy)return false
    lock(true);warn("")
    try{
      await api(path,body,method)
      await load()
      return true
    }catch(e){warn(String(e));return false}finally{lock(false)}
  }
  async function submit(e:FormEvent<HTMLFormElement>,path:string){
    e.preventDefault()
    const node=e.currentTarget
    const fields=Object.fromEntries(new FormData(node))
    const form:Record<string,unknown>={}
    for(const [k,v] of Object.entries(fields))form[k]=v?(k==="deadline"||k==="at"?new Date(String(v)).toISOString():v):null
    if(await update(path,form)){
      node.reset()
      if(path.endsWith("/draft"))select("approval")
    }
  }
  const accountTabs:[Tab,string][]=[["accounts","消息来源"],["watches","关注规则"]]
  if(window.cook)accountTabs.push(["publishing","发布与部署"])
  if(services)accountTabs.push(["services","其他连接"])
  const connectionTabs=center&&<div className="account-tabs">
    {accountTabs.map(([key,label])=>
      <button key={key} className={tab===key?"chosen":""} aria-pressed={tab===key} onClick={()=>navigate(key)}>{label}</button>)}
  </div>
  if(tab==="publishing"||tab==="services")return <div className="accounts">{connectionTabs}
    {tab==="publishing"?<PublishConnections/>:<div className="other-connections">{services}</div>}
  </div>
  if(!data)return <>{connectionTabs}<p>{error||"正在读取关注事项…"}</p>
    {error&&<button onClick={load}>重新加载</button>}</>
  const {connections:c,goals,rules,items,drafts}=data
  const review=drafts.filter(d=>d.status==="pending").length
  return <div className={"panel personal"+(center?" accounts":"")}>
    {connectionTabs||<div className="row tabs">{(Object.keys(tabs) as (keyof typeof tabs)[]).map(k=><button className={tab===k?"chosen":""} key={k}
      onClick={()=>navigate(k)}>{tabs[k]}{k==="approval"&&review?" · "+review:""}</button>)}</div>}
    {error&&<p role="alert">{error}</p>}
    {tab==="follow"&&<>
      {!items.some(i=>!i.closed)&&<p>暂时没有要跟进的事项。连接应用后，添加你关注的关键词。</p>}
      {items.filter(i=>!i.closed).map(i=><section key={i.id}>
        <b>{i.title}</b>{i.mode==="semantic"&&<small>模型筛选 · 请核对原文</small>}<p style={{whiteSpace:"pre-line"}}>{i.detail}</p>
        <a href={i.link} target="_blank" rel="noreferrer">查看来源 <ExternalLink/></a>
        {i.text&&<p>{i.text}</p>}
        {i.follow_at&&<small>将在 {when(i.follow_at)} 再提醒　{i.reminder}</small>}
        <details><summary>安排跟进</summary>
          <form onSubmit={e=>submit(e,"findings/"+i.id+"/reminder")}>
            <label>下一步<input name="text" required maxLength={250} defaultValue={i.reminder||""} placeholder="例如，确认设计稿是否按时交付"/></label>
            <label>提醒时间<input type="datetime-local" name="at" required/></label>
            <button disabled={busy} className="solid">保存跟进</button>
          </form>
        </details>
        <div className="row">
          {i.session_id&&<button onClick={()=>visit(i.session_id!).catch(e=>warn(String(e)))}>只读会话</button>}
          <button onClick={()=>update("findings/"+i.id+"/follow?hours=24")}>24 小时后提醒</button>
          <button onClick={()=>update("findings/"+i.id+"/follow?hours=0")}><Check/>完成</button>
        </div>
        {i.mode==="prepare"&&i.text&&c.google&&c.recipients.length>0&&
          !drafts.some(d=>d.item===i.id&&!(["expired","rejected"].includes(d.status)))&&
          <details><summary>修改草稿并提交审批</summary>
            <form onSubmit={e=>submit(e,"findings/"+i.id+"/draft")}>
              <select name="recipient" defaultValue="" required><option value="" disabled>选择收件人</option>
                {c.recipients.map(r=><option key={r}>{r}</option>)}</select>
              <input name="subject" required maxLength={200} defaultValue={i.title.slice(0,190)}/>
              <textarea name="body" required maxLength={30000} defaultValue={i.text}/>
              <button disabled={busy} className="solid">提交审批</button>
            </form>
          </details>}
      </section>)}
    </>}
    {tab==="goals"&&<>
      <p>保存你明确指定的目标。最近 8 条相关目标会随对应项目的普通对话发送给模型。到期会在收件箱提醒。</p>
      <form onSubmit={e=>submit(e,"goals")}>
        <textarea name="text" required maxLength={2000} placeholder="例如，这个月把推理服务的首字延迟降低 20%"/>
        <select name="project_id"><option value="">所有项目</option>{projects.filter(p=>!p.archived).map(p=>
          <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <label>到期提醒（可选）<input type="datetime-local" name="deadline"/></label>
        <button disabled={busy} className="solid">保存目标</button>
      </form>
      {goals.map(g=><section key={g.id}><p>{g.text}</p>
        <small>{projects.find(p=>p.id===g.project_id)?.name||"所有项目"} {when(g.deadline)}</small>
        <button onClick={()=>confirm("同时移除关联的关注规则？历史记录将保留。")&&update("goals/"+g.id,{},"DELETE")}>移除</button></section>)}
    </>}
    {tab==="watches"&&<WatchRules {...{c,rules,goals,busy,update}} initial={source} connect={()=>navigate("accounts")}/>}
    {tab==="approval"&&<>
      {!drafts.length&&<p>提交草稿后，核对收件人、主题和正文，再决定是否发送。</p>}
      {drafts.map(d=><section key={d.id}>
        <b>{states[d.status]} · {d.recipient}</b>
        <p>{d.subject}</p><pre>{d.body}</pre>
        {d.status==="pending"&&<>
          <small>有效期至 {when(d.expires)}</small>
          <div className="row"><button disabled={busy} onClick={()=>update("approvals/"+d.id+"/decision",{digest:d.digest,approve:false})}>拒绝</button>
            <button disabled={busy} className="solid" onClick={()=>confirm("确认通过 Gmail 向 "+d.recipient+" 发送当前版本？")&&
              update("approvals/"+d.id+"/decision",{digest:d.digest,approve:true})}><MailCheck/>批准并发送</button></div>
        </>}
      </section>)}
    </>}
    {tab==="memory"&&data.learning&&<Memories projects={projects}/>}
    {tab==="memory"&&!data.learning&&<>
      <p>把希望助理记住的偏好写在这里。普通任务会使用最近 12 条适用的记忆。外部资料审阅不读取这些内容。删除后不再注入新请求，已有会话记录保留。</p>
      <form onSubmit={e=>submit(e,"memories")}>
        <label>偏好或背景<textarea required name="text" maxLength={750} placeholder="例如，周报先给结论，再列风险和负责人。"/></label>
        <select aria-label="记忆范围" name="project_id"><option value="">所有项目</option>
          {projects.filter(p=>!p.archived).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <button className="solid" disabled={busy}>保存记忆</button>
      </form>
      {data.memories?.map(m=><section key={m.id}>
        <p>{m.text}</p><small>{m.project_id?projects.find(p=>p.id===m.project_id)?.name||"已归档项目":"所有项目"}</small>
        <button disabled={busy} onClick={()=>update("memories/"+m.id,{},"DELETE")}>删除记忆</button>
      </section>)}
    </>}
    {tab==="accounts"&&<AccountSources {...{c,update,busy}} reload={load} start={s=>navigate("watches",s)}/>}
  </div>
}
