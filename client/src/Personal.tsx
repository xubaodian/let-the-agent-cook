import {Memories} from "./Memories"
import {useEffect,useState,type FormEvent} from "react"
import {ExternalLink,RefreshCw,Check,MailCheck} from "lucide-react"
import {api,type Project} from "./api"

type Goal={id:string;text:string;project_id:string|null;deadline?:string}
type Rule={waiting?:number;id:string;goal_id:string;keyword:string;source:string;mode:string;checked?:string;error?:string}
type Item={reminder?:string;id:string;mode:string;title:string;detail:string;link:string;text?:string;session_id?:string;closed:number;follow_at?:string}
type Draft={id:string;item:string;recipient:string;subject:string;body:string;expires:string;status:string;digest:string}
type Dashboard={learning?:boolean;memories?:Goal[];goals:Goal[];rules:Rule[];items:Item[];drafts:Draft[];
  connections:{local?:boolean;manageGoogle?:boolean;manageGitHub?:boolean;temporary?:boolean;locked?:boolean;google:boolean;oauth:boolean;github:boolean;recipients:string[]}}
const labels:Record<string,string>={notify:"只提醒",suggest:"整理建议",prepare:"起草邮件",semantic:"按描述主动筛选"}
const states:Record<string,string>={pending:"待批准",sent:"已发送",sending:"发送中",unknown:"结果未知，请核对发件箱",rejected:"已拒绝",expired:"已过期"}
const when=(t?:string)=>t?new Date(t).toLocaleString():""
const tabs=["待跟进","目标","关注规则","审批","连接","记忆"]

export function Personal({projects,visit}:{projects:Project[];visit:(id:string)=>Promise<void>}){
  const [data,display]=useState<Dashboard>()
  const [tab,select]=useState(0)
  const [error,warn]=useState("")
  const [busy,lock]=useState(false)
  const [mode,choose]=useState("notify")
  const [auth,link]=useState("")
  async function load(){
    try{display(await api<Dashboard>("personal"))}catch(e){warn(String(e))}
  }
  useEffect(()=>{load();const id=setInterval(load,15000);return ()=>clearInterval(id)},[])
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
      if(path==="watches")choose("notify")
      if(path.endsWith("/draft"))select(3)
    }
  }
  async function saveCredential(e:FormEvent<HTMLFormElement>,path:string){
    e.preventDefault()
    const form=e.currentTarget
    const values=Object.fromEntries(new FormData(form))
    form.reset()
    link("")
    if(await update("connections/"+path,values,"PUT")&&path==="google/client")await authorize()
  }
  async function authorize(){
    try{
      const {url}=await api<{url:string}>("connections/google",{})
      if(new URL(url).origin==="https://accounts.google.com")link(url)
    }catch(e){warn(String(e))}
  }
  if(!data)return <p>{error||"正在读取关注事项…"}</p>
  const {connections:c,goals,rules,items,drafts}=data
  const review=drafts.filter(d=>d.status==="pending").length
  return <div className="panel personal">
    <div className="row tabs">{tabs.map((t,i)=><button className={tab===i?"chosen":""} key={t}
      onClick={()=>{select(i);warn("")}}>{t}{i===3&&review?" · "+review:""}</button>)}</div>
    {error&&<p role="alert">{error}</p>}
    {tab===0&&<>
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
    {tab===1&&<>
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
    {tab===2&&<>
      <p>每 5 分钟匹配一次标题和摘要。未配置规则的来源不会被读取。</p>
      {c.google||c.github?<form onSubmit={e=>submit(e,"watches")}>
        <div className="row"><select name="source">
          {c.google&&<><option value="gmail">Gmail 新邮件</option><option value="calendar">24 小时内的日程</option></>}
          {c.github&&<option value="github">GitHub 通知</option>}</select>
          </div>
        <select name="goal_id"><option value="">不关联目标</option>{goals.map(g=><option key={g.id} value={g.id}>{g.text.slice(0,50)}</option>)}</select>
        <select name="mode" value={mode} onChange={e=>choose(e.target.value)}>
          {Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
        <label>{mode==="semantic"?"什么事情需要你跟进？":"关键词"}<input name="keyword" placeholder={mode==="semantic"?"例如，需要我确认时间或补充资料的邮件":"例如，发布计划"} required maxLength={150}/></label>
        {mode==="semantic"?<p>开启后，所选来源的新标题和摘要会交给模型筛选，附上关注条件和关联目标。每条规则每 24 小时最多 5 批，每批最多 10 条，其余排队等待。只生成提醒。</p>:mode!=="notify"&&<p>启用即同意将命中的资料摘要和关联目标发送给当前模型。每条规则 24 小时最多自动生成 5 次。邮件发送仍需单独批准。</p>}
        <button disabled={busy} className="solid">开始关注</button>
      </form>:<button onClick={()=>select(4)} className="accent">连接应用</button>}
      {rules.map(r=><section key={r.id}>
        <b>{r.keyword}</b><p>{r.source} · {labels[r.mode]} · {r.checked?when(r.checked):"等待首次检查"}</p>
        {!!r.waiting&&<p>还有 {r.waiting} 条摘要等待筛选</p>}
        {r.error&&<p role="alert">{r.error}</p>}
        <div className="row"><button disabled={busy} onClick={()=>update("watches/"+r.id+"/check")}><RefreshCw/>立即检查</button>
          <button disabled={busy} onClick={()=>update("watches/"+r.id,{},"DELETE")}>停止关注</button></div>
      </section>)}
    </>}
    {tab===3&&<>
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
    {tab===5&&data.learning&&<Memories projects={projects}/>}
    {tab===5&&!data.learning&&<>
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
    {tab===4&&<>
      {c.local&&<p>{c.locked?"系统凭据库已锁定，请解锁后重启。":c.temporary?"凭据仅在本次运行中生效，重启服务后需要重新连接。":"本机连接优先使用系统凭据库。换账号前请先移除该账号的关注规则。"}</p>}
      <section><b>Google · {c.google?"已配置":"未连接"}</b>
        <p>读取 Gmail 和日历。{c.recipients.length?"服务端已允许向指定地址审批发送。":"服务端未开放邮件发送。"}</p>
        {c.oauth?c.google?<button onClick={()=>confirm("停止使用本地授权？如需撤销授权，请到 Google 账户中处理。")&&
          (link(""),update("connections/google",{},"DELETE"))}>断开连接</button>:
          auth?<><a href={auth} target="_blank" rel="noreferrer">打开 Google 授权页面 <ExternalLink/></a>
            <button onClick={authorize}>重新生成链接</button></>:
            <button className="accent" onClick={authorize}>连接 Google</button>:c.manageGoogle?
            <form onSubmit={e=>saveCredential(e,"google/client")}>
              <p>在 Google Cloud 中启用 Gmail 和 Calendar API，创建桌面应用 OAuth 客户端。</p>
              <label>客户端 ID<input name="client_id" required autoComplete="off"/></label>
              <label>客户端密钥<input name="secret" required type="password" autoComplete="off"/></label>
              <button disabled={busy||c.locked} className="accent">保存并准备授权</button>
            </form>:<p>由服务端环境变量管理。OAuth 配置见部署文档。</p>}
        {c.manageGoogle&&c.oauth&&!c.google&&<button disabled={busy} onClick={()=>{link("");update("connections/google",{},"DELETE")}}>清除客户端配置</button>}
      </section>
      <section><b>GitHub · {c.github?"已配置":"未连接"}</b>{c.manageGitHub?c.github?
        <button disabled={busy} onClick={()=>update("connections/github",{},"DELETE")}>断开 GitHub</button>:
        <form onSubmit={e=>saveCredential(e,"github")}>
          <label>GitHub Token<input name="token" type="password" autoComplete="off" required placeholder="需有读取通知的权限"/></label>
          <button className="accent" disabled={busy||c.locked}>验证并连接 GitHub</button>
        </form>:<p>通过环境变量 AGENT_COOK_GITHUB_TOKEN 管理。</p>}</section>
      <button onClick={load}><RefreshCw/>刷新状态</button>
    </>}
  </div>
}
