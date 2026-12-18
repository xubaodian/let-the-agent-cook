import {useState,useEffect} from "react"
import {api,type Project} from "./api"

const kinds={fact:"事实",experience:"经验",preference:"偏好",decision:"决策",constraint:"约束"}
const actions={add:"新增",update:"修改",merge:"合并",archive:"归档"}
type Note={id:string;version:number;kind:keyof typeof kinds;project_id:string|null;text:string;archived:number;pinned:number
  stamp:string;origin:string;evidence:string;recalled:number}
type Offer=Pick<Note,"project_id"|"id"|"origin"|"evidence">&{payload:{action:keyof typeof actions;text:string;targets:Record<string,number>;kind:keyof typeof kinds}}
type Dashboard={notes:Note[];pending:Offer[];enabled:boolean;failed:number}

export function Memories({projects,project=""}:{projects:Project[];project?:string}){
  const [d,set]=useState<Dashboard>(), [error,warn]=useState(""), [busy,lock]=useState(false)
  const [edit,select]=useState<Note>(),[history,view]=useState<Note[]>([]),[filter,search]=useState("")
  const [archived,archive]=useState(false)
  const read=()=>api<Dashboard>("memory?project="+project).then(set)
  useEffect(()=>{const reload=()=>read().catch(e=>warn(String(e)));reload()
    const id=setInterval(reload,15000);return ()=>clearInterval(id)},[project])
  async function change(url:string,body:object,method="POST"){
    lock(true);warn("")
    try{await api(url,body,method);await read();select(undefined);view([]);return true}
    catch(e){warn(String(e));return false}finally{lock(false)}
  }
  const scope=(id:string|null)=>id?projects.find(p=>p.id===id)?.name||"已归档项目":"所有项目"
  const source=(n:Offer|Note)=><small>{scope(n.project_id)} · {({reflection:"任务反思",agent:"助理提议",user:"手动",approved:"已审批",consolidation:"定期整理"} as Record<string,string>)[n.origin]} {n.evidence!=="[]"&&<details><summary>来源记录</summary>{n.evidence}</details>}</small>
  return <div className="mem">
    {error&&<p role="alert">{error}</p>}
    {d&&<>
      {!project&&<>
        <label><input type="checkbox" checked={d.enabled} disabled={busy} onChange={()=>change("memory/options?action="+(d.enabled?"disable":"enable"),{})}/>后台学习</label>
        <p>用默认模型处理任务摘要并整理项目经验，每 3 小时检查新增内容，可能产生模型费用。跨项目变更经你确认后生效。</p>
        <button disabled={!d.enabled||busy} onClick={()=>change("memory/options?action=review",{})}>立即整理{d.failed>0?" · 重试 "+d.failed+" 项":""}</button>
      </>}
      {d.pending.length>0&&<h3>待确认 · {d.pending.length}</h3>}
      {d.pending.map(p=><section key={p.id}>
        <b>{actions[p.payload.action]} · {kinds[p.payload.kind]}</b>　{source(p)}
        {Object.keys(p.payload.targets).map(id=><p key={id}>原文　{d.notes.find(n=>n.id===id)?.text}</p>)}
        <form onSubmit={e=>{e.preventDefault();const text=new FormData(e.currentTarget).get("text")
          change("memory/"+p.id+"/decide",{accept:true,text})}}>
          {p.payload.action!=="archive"&&<textarea required maxLength={750} name="text" defaultValue={p.payload.text}/>}
          <div className="row"><button type="button" disabled={busy} onClick={()=>change("memory/"+p.id+"/decide",{accept:false})}>拒绝</button>
            <button className="solid" disabled={busy}>批准变更</button></div>
        </form>
      </section>)}
      <form className="cardform" key={edit?.id||"new"} onSubmit={async e=>{
        e.preventDefault();const form=e.currentTarget, f=new FormData(form)
        const ok=await change("memory?project="+(edit?edit.project_id||"":project||f.get("scope")||""),
          {text:f.get("text"),kind:f.get("kind"),pinned:f.has("pin"),...(edit?{action:"update",targets:{[edit.id]:edit.version}}:{})},"PUT")
        if(ok)form.reset()
      }}>
        <label>偏好或背景<textarea name="text" required maxLength={750} defaultValue={edit?.text}/></label>
        <div className="row">
          {!project&&!edit&&<select name="scope" aria-label="记忆范围"><option value="">所有项目</option>
            {projects.filter(p=>!p.archived).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>}
          <select name="kind" aria-label="记忆类型" defaultValue={edit?.kind||"preference"}>
            {Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
          <label><input type="checkbox" name="pin" defaultChecked={!!edit?.pinned}/>置顶</label>
          {edit&&<button type="button" onClick={()=>select(undefined)}>放弃</button>}
          <button className="solid" disabled={busy}>保存记忆</button>
        </div>
      </form>
      <div className="row"><input placeholder="搜索记忆" value={filter} onChange={e=>search(e.target.value)}/>
        <button onClick={()=>archive(!archived)}>{archived?"返回":"已归档"}</button></div>
      {d.notes.filter(n=>!!n.archived===archived&&n.text.includes(filter)).map(n=><section key={n.id}>
        <small>{n.pinned?"置顶 · ":""}{kinds[n.kind]} · v{n.version} · 召回 {n.recalled||0} 次　</small>{source(n)}
        <p>{n.text}</p><div className="row">
        {!archived&&<><button onClick={()=>select(n)}>编辑</button>
        <button disabled={busy} onClick={()=>change("memory?project="+(n.project_id||""),{action:"archive",targets:{[n.id]:n.version}},"PUT")}>归档</button></>}
        <button onClick={()=>history[0]?.id===n.id?view([]):api<Note[]>("memory/"+n.id+"/history").then(view).catch(e=>warn(String(e)))}>版本历史</button>
        <button disabled={busy} title="永久删除所有版本" onClick={()=>change("memories/"+n.id,{},"DELETE")}>删除记忆</button></div>
        {history[0]?.id===n.id&&history.filter(h=>!h.archived).map(h=><div key={h.version}><small>v{h.version} · {h.stamp.slice(0,10)}</small> {h.text}
          {h.version!==n.version&&<button disabled={busy} onClick={()=>change("memory/"+n.id+"/restore?version="+h.version+"&current="+n.version,{})}>恢复此版本</button>}</div>)}
      </section>)}
    </>}
  </div>
}
