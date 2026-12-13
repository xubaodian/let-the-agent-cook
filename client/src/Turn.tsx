import {useEffect,useState} from "react"
import {Check, CircleAlert, FileText, LoaderCircle, Terminal} from "lucide-react"
import {type Log, type Run, type Asset, active, stream} from "./api"
import {Message} from "./Preview"

export function Turn({run,assets,open,finish,signalState}:{
  run:Run; assets:Asset[]; open:(a:Asset)=>void; finish:()=>void; signalState:(s:string)=>void
}) {
  const [logs,set]=useState<Log[]>([])
  const [expanded,expand]=useState(false)
  const [lost,show]=useState("")
  const busy=active(run)
  useEffect(()=>{
    if(!busy && (!expanded||logs.length))return
    const stop=new AbortController()
    stream(run.run_id,stop.signal,items=>{
      set(old=>old.concat(items.filter(item=>item.seq>(old.at(-1)?.seq||0))))
      if(busy)for(const {type} of items){
        if(type==="run.pausing"||type==="run.paused"||type==="run.resumed"||type==="run.started") signalState(type)
      }
    },show).then(()=>{if(!stop.signal.aborted && busy) finish()})
    return ()=>stop.abort()
  },[run.run_id,busy,busy||expanded])
  const thread=logs.filter(e=>!e.parent_run_id)
  const tools=logs.filter(e=>e.type==="tool.started")
  const done=new Map(logs.filter(e=>e.type==="tool.finished").map(e=>[e.data.tool_call_id,e]))
  const last=thread.findLast(e=>e.type==="model.started")
  const text=thread.filter(e=>e.type==="message.delta"&&e.seq>(last?.seq||0)).map(e=>e.data.text).join("")
  const title=tools.at(-1)?.data.name
  return <article>
    <div className="question">{run.task}</div>
    {run.origin==="cli"?<small>来自本机 CLI · 会话快照</small>:<button className="trace" aria-expanded={expanded} onClick={()=>expand(!expanded)}>
      {busy?<LoaderCircle className="spin"/>:<Terminal/>}
      {busy?(run.status==="queued"&&!logs.length?"等待运行":title?"已调用 "+title:"正在处理"):"执行记录"}
      {!!tools.length&&" · "+tools.length+" 次工具调用"} {expanded?"⌃":"⌄"}</button>}
    <small>{run.model}</small>
    {lost&&<p aria-live="polite">{lost}</p>}
    {expanded&&<section className="events">
      {tools.map(e=>{
        const result=done.get(e.data.tool_call_id)
        const Icon=!result?CircleAlert:result.data.is_error?CircleAlert:Check
        return <details key={e.seq}><summary><Icon size={14}/> {e.data.name} · {result?(result.data.is_error?"报错":"完成"):busy?"运行中":"中断"}</summary>
          <code>{e.data.tool_call_id} · {new Date(e.timestamp).toLocaleTimeString()}</code></details>
      })}
      {thread.filter(e=>e.type==="model.finished").map(e=><small key={e.seq}>第 {e.data.turn} 轮 · {e.data.prompt_tokens?.toLocaleString()||"—"} tokens</small>)}
    </section>}
    {thread.filter(e=>e.type==="run.steering").map(e=><div key={e.seq} className="question">{e.data.text}</div>)}
    {logs.filter(e=>e.type==="ui.attached").map(e=><details key={e.seq}><summary>{e.data.attachment?.kind}</summary>
      <pre>{JSON.stringify(e.data.attachment?.data,null,2)}</pre></details>)}
    <Message text={busy?text:run.text||""}/>
    {run.error&&<p role="alert">{run.error}</p>}
    {run.status==="cancelled"&&<small>已停止</small>}
    <div className="assets">{assets.map(a=><button key={a.id} onClick={()=>open(a)}>
      <FileText/><span>{a.name}</span><small>v{a.version}</small></button>)}</div>
  </article>
}
