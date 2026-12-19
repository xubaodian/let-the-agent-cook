import {useState,useEffect,useRef} from "react"
import {BookOpen,Plus,Settings2} from "lucide-react"
import {api,type Project} from "./api"
import {SearchSelect} from "./Select"
import "./memory.css"

const kinds={fact:"事实",experience:"经验",preference:"偏好",decision:"决策",constraint:"约束"}
const actions={add:"新增",update:"修改",merge:"合并",archive:"归档"}
const origins:Record<string,string>={reflection:"任务反思",agent:"助理提议",user:"手动",approved:"已审批",consolidation:"定期整理"}
type Note={id:string;version:number;kind:keyof typeof kinds;project_id:string|null;text:string;archived:number;pinned:number
  stamp:string;origin:string;evidence:string;recalled:number}
type Offer=Pick<Note,"project_id"|"id"|"origin"|"evidence">&{payload:{action:keyof typeof actions;text:string;targets:Record<string,number>;kind:keyof typeof kinds}}
type Dashboard={notes:Note[];pending:Offer[];enabled:boolean;failed:number}
type Props={projects:Project[];project?:string;browse?:boolean;guided?:()=>void}
const tabs={active:"记忆",pending:"待确认",archived:"已归档"}

export function Memories({projects,project="",browse,guided}:Props){
  const [d,set]=useState<Dashboard>(), [error,warn]=useState(""), [busy,lock]=useState(false)
  const [edit,select]=useState<Note>(),[history,view]=useState<Note[]>([]),[filter,search]=useState("")
  const [mode,show]=useState<keyof typeof tabs>("active")
  const [kind,type]=useState(""),[scope,limit]=useState(project||"*")
  const [creating,create]=useState(!browse),[target,assign]=useState(project)
  const [deleting,confirmDelete]=useState("")
  const form=useRef<HTMLFormElement>(null)
  const request=useRef(0)
  async function read(){
    const id=++request.current
    const result=await api<Dashboard>("memory?project="+encodeURIComponent(project))
    if(id===request.current)set(result)
  }
  useEffect(()=>{
    const reload=()=>read().catch(e=>warn(String(e)))
    reload()
    const id=setInterval(reload,15000)
    return ()=>{++request.current;clearInterval(id)}
  },[project])
  async function change(url:string,body:object,method="POST"){
    lock(true);warn("")
    try{await api(url,body,method);await read();view([]);confirmDelete("");return true}
    catch(e){warn(String(e));return false}finally{lock(false)}
  }
  if(!d)return error?<p role="alert">{error}</p>:<p>正在读取记忆…</p>
  const label=(id:string|null)=>id?projects.find(p=>p.id===id)?.name||"已归档项目":"全局"
  const scopes=[{value:"",label:"全局 · 所有项目"},...projects.filter(p=>!p.archived).map(p=>({value:p.id,label:p.name}))]
  const source=(n:Offer|Note)=><div className="memory-source"><small>{label(n.project_id)} · {origins[n.origin]||n.origin}</small>
    {n.evidence&&n.evidence!=="[]"&&<details><summary>来源记录</summary>{n.evidence}</details>}</div>
  const matches=(id:string|null,k:string,text:string)=>(scope==="*"||(id||"")===scope)&&(!kind||kind===k)
    &&text.toLowerCase().includes(filter.trim().toLowerCase())
  const notes=d.notes.filter(n=>matches(n.project_id,n.kind,n.text))
  const offers=d.pending.filter(p=>matches(p.project_id,p.payload.kind,[p.payload.text,
    ...Object.keys(p.payload.targets).map(id=>d.notes.find(n=>n.id===id)?.text)].join(" ")))
  const visible=notes.filter(n=>!!n.archived===(mode==="archived"))
  const count={active:notes.filter(n=>!n.archived).length,pending:offers.length,archived:notes.filter(n=>n.archived).length}
  function editor(n?:Note){
    select(n);create(true);assign(n?.project_id||scopes.find(o=>o.value===scope)?.value||"")
    requestAnimationFrame(()=>{form.current?.scrollIntoView({block:"nearest"});form.current?.querySelector("textarea")?.focus()})
  }
  function cancel(){select(undefined);create(!browse)}
  return <div className="mem">
    {error&&<p role="alert">{error}</p>}
    {!guided&&<>
      <div className="row memory-tabs">
        {(Object.keys(tabs) as (keyof typeof tabs)[]).map(key=><button key={key} aria-pressed={mode===key}
          onClick={()=>{show(key);view([]);confirmDelete("")}}>{tabs[key]} · {count[key]}</button>)}
        {browse&&<button className="accent" onClick={()=>editor()} disabled={creating}><Plus/>新记忆</button>}
      </div>
      <div className="memory-filter">
        <input type="search" placeholder="搜索记忆" aria-label="搜索记忆" value={filter} onChange={e=>search(e.target.value)}/>
        {!project&&<SearchSelect label="按项目筛选" value={scope} choose={limit}
          options={[{value:"*",label:"全部范围"},...scopes,...projects.filter(p=>p.archived).map(p=>({value:p.id,label:p.name+" · 已归档"}))]}/>}
        <select aria-label="按类型筛选" value={kind} onChange={e=>type(e.target.value)}>
          <option value="">所有类型</option>
          {Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
      </div>
    </>}
    {creating&&<form className="cardform" ref={form} key={edit?.id||"new"} onSubmit={async e=>{
      e.preventDefault()
      const node=e.currentTarget,f=new FormData(node)
      const ok=await change("memory?project="+encodeURIComponent(edit?edit.project_id||"":target),
        {text:f.get("text"),kind:f.get("kind"),pinned:f.has("pin"),...(edit?{action:"update",targets:{[edit.id]:edit.version}}:{})},"PUT")
      if(ok){node.reset();cancel();show("active");search("");type("");limit(project||"*");guided?.()}
    }}>
      <label>偏好或背景<textarea name="text" required maxLength={750} defaultValue={edit?.text} placeholder="例如，报告先写结论，最后附上来源。"/></label>
      <div className="row">
        {!project&&!edit&&<SearchSelect label="记忆范围" value={target} options={scopes} choose={assign}/>}
        {edit&&<small>{label(edit.project_id)}</small>}
        <select name="kind" aria-label="记忆类型" defaultValue={edit?.kind||"preference"}>
          {Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
        <label><input type="checkbox" name="pin" defaultChecked={!!edit?.pinned}/>置顶</label>
        {(edit||browse)&&<button type="button" onClick={cancel}>放弃</button>}
        <button className="solid" disabled={busy}>保存记忆</button>
      </div>
    </form>}
    {!guided&&<>
      {!count[mode]&&<div className="memory-empty"><BookOpen/>
        <p>{filter||kind||(!project&&scope!=="*")?"没有符合条件的记忆。":({pending:"暂时没有需要确认的变更。",active:"还没有记忆。试着添加一条写作偏好。",archived:"还没有归档的记忆。"})[mode]}</p>
        {(filter||kind||(!project&&scope!=="*"))&&<button onClick={()=>{search("");type("");limit(project||"*")}}>重置筛选</button>}
      </div>}
      {mode==="pending"?offers.map(p=><section key={p.id}>
        <b>{actions[p.payload.action]} · {kinds[p.payload.kind]}</b>{source(p)}
        {Object.keys(p.payload.targets).map(id=><p key={id}>原文　{d.notes.find(n=>n.id===id)?.text}</p>)}
        <form onSubmit={e=>{e.preventDefault();const text=new FormData(e.currentTarget).get("text")
          change("memory/"+p.id+"/decide",{accept:true,text})}}>
          {p.payload.action!=="archive"&&<textarea aria-label="建议内容" required maxLength={750} name="text" defaultValue={p.payload.text}/>}
          <div className="row"><button type="button" disabled={busy} onClick={()=>change("memory/"+p.id+"/decide",{accept:false})}>拒绝</button>
            <button className="solid" disabled={busy}>批准变更</button></div>
        </form>
      </section>):visible.map(n=><section key={n.id}>
        <div className="row"><small>{n.pinned?"置顶 · ":""}{kinds[n.kind]} · v{n.version} · 召回 {n.recalled||0} 次</small>{source(n)}</div>
        <p>{n.text}</p><div className="row memory-actions">
        {!n.archived&&<><button disabled={busy} onClick={()=>editor(n)}>编辑</button>
        <button disabled={busy} onClick={()=>change("memory?project="+(n.project_id||""),{action:"archive",targets:{[n.id]:n.version}},"PUT")}>归档</button></>}
        <button onClick={()=>history[0]?.id===n.id?view([]):api<Note[]>("memory/"+n.id+"/history").then(view).catch(e=>warn(String(e)))}>版本历史</button>
        <button disabled={busy} title="永久删除所有版本" onClick={()=>confirmDelete(n.id)}>删除记忆</button></div>
        {deleting===n.id&&<div className="row" role="alert">删除全部版本后无法恢复。
          <button disabled={busy} onClick={()=>confirmDelete("")}>取消</button>
          <button disabled={busy} onClick={()=>change("memories/"+n.id,{},"DELETE").then(ok=>{if(ok&&edit?.id===n.id)cancel()})}>确认删除</button></div>}
        {history[0]?.id===n.id&&history.filter(h=>!h.archived).map(h=><div key={h.version}><small>v{h.version} · {h.stamp.slice(0,10)}</small> {h.text}
          {h.version!==n.version&&<button disabled={busy} onClick={()=>change("memory/"+n.id+"/restore?version="+h.version+"&current="+n.version,{})}>恢复此版本</button>}</div>)}
      </section>)}
      {!project&&<details className="learning-options">
        <summary><Settings2/>后台学习 · {d.enabled?"已开启":"已关闭"}{d.failed>0?" · "+d.failed+" 项失败":""}</summary>
        <label><input type="checkbox" checked={d.enabled} disabled={busy} onChange={()=>change("memory/options?action="+(d.enabled?"disable":"enable"),{})}/>后台学习</label>
        <p>用默认模型处理任务摘要并整理项目经验，每 3 小时检查新增内容，可能产生模型费用。跨项目变更经你确认后生效。</p>
        <button disabled={!d.enabled||busy} onClick={()=>change("memory/options?action=review",{})}>立即整理{d.failed>0?" · 重试 "+d.failed+" 项":""}</button>
      </details>}
    </>}
  </div>
}
