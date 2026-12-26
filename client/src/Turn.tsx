import {effortLabels} from "./Reasoning"
import {RunUsage} from "./Usage"
import {Plan} from "./Plan"
import {memo, useEffect, useId, useMemo, useState} from "react"
import {History,Check, ChevronRight, CircleAlert, LoaderCircle, Terminal} from "lucide-react"
import {type Log, type Run, type Asset, active, stream} from "./api"
import {Message} from "./Preview"
import {PublicationCard,type Receipt} from "./Publish"
import {Delivery} from "./Deliveries"
import {append, timeline, type Tool} from "./timeline"

const Progress=memo(Message)
const labels:Record<string,string>={
  read_connector:"读取已连接应用",team:"规划与协作",memory:"查阅与整理记忆",web_search:"搜索网页",web_fetch:"读取网页",read_file:"读取文件",write_file:"写入文件",
  copy_file:"复制文件",delegate:"分配子任务",ls:"查看目录",search_files:"搜索文件",run_command:"运行命令",
  generate_image:"生成图片",playwright:"浏览页面",publish_artifact:"准备发布包",request_publication:"准备发布确认",submit_results:"提交成果",install_dependencies:"安装依赖"
}
function Tools({tools,busy}:{tools:Tool[];busy:boolean}){
  const groups:(Tool&{count:number})[]=[]
  for(const tool of tools){
    const prev=groups.at(-1)
    if(prev&&prev.name===tool.name&&prev.state===tool.state&&prev.child===tool.child)prev.count++
    else groups.push({...tool,count:1})
  }
  return <div className="tool-list">{groups.map(({name,state,count,child},i)=>{
    const running=state==="running"&&busy
    const status=state==="done"?"完成":state==="failed"?"失败":running?"进行中":"中断"
    return <span key={i} title={name+" · "+status} className={state==="done"?"done":running?"working":"failed"}>
      {state==="done"?<Check/>:running?<LoaderCircle className="spin"/>:<CircleAlert/>}
      {child&&"子任务 · "}{labels[name]||name}{count>1&&" × "+count}
      {state!=="done"&&" · "+status}
    </span>
  })}</div>
}

// The cursor includes events omitted from the rendered timeline (e.g. pause and recovery).
export type ProgressSnapshot={
  logs:Log[]; cursor:number; phase:string; restored?:Run["restored"]; complete?:boolean
}

export function Turn({run,progress,assets,open,finish,signalState,autoReview}:{
  progress:Map<string,ProgressSnapshot>
  autoReview?:boolean;
  run:Run; assets:Asset[]; open:(a:Asset)=>void; finish:()=>void; signalState:(s:string)=>void
}) {
  const [snapshot,render]=useState<ProgressSnapshot>(()=>progress.get(run.run_id)??{logs:[],cursor:0,phase:""})
  const {logs,phase}=snapshot
  const restored=run.restored??snapshot.restored
  const traceId=useId()
  const [traceOpen,toggleTrace]=useState<boolean>()
  const [lost,show]=useState("")
  const [receipt,record]=useState<Receipt>()
  const busy=active(run)
  const cli=run.origin==="cli"
  // Follow status until the reader makes an explicit choice for this run.
  const expanded=traceOpen??(busy||run.status==="failed")
  useEffect(()=>{
    if(cli)return
    if(busy&&phase)signalState(phase)
    if(snapshot.complete){
      if(busy)finish()
      return
    }
    const stop=new AbortController()
    let current=snapshot
    function save(next:ProgressSnapshot){
      current=next
      progress.set(run.run_id,next)
      render(next)
    }
    void stream(run.run_id,stop.signal,{
      after:current.cursor,live:busy,retrying:show,refresh:finish,
      receive(items){
        if(stop.signal.aborted)return
        const next={...current,logs:append(current.logs,items),cursor:items.at(-1)!.seq}
        for(const {type,parent_run_id,data} of items){
          if(parent_run_id)continue
          if(type==="context.restored"&&data.source)next.restored={source:data.source,rounds:data.rounds??0,
            files:data.files??0,partial:!!data.partial,legacy:data.legacy}
          if(["run.pausing","run.paused","run.resumed","run.started"].includes(type))next.phase=type
        }
        if(busy&&next.phase!==current.phase)signalState(next.phase)
        save(next)
      }
    }).then(complete=>{
      if(stop.signal.aborted||!complete)return
      save({...current,complete:true})
      if(busy)finish()
    })
    return ()=>stop.abort()
  },[run.run_id,busy,cli,progress])
  const {rows,answer,current,submitted,count,rounds,failed}=useMemo(()=>timeline(logs),[logs])
  const text=busy?(submitted?"":answer):assets.length?"":run.text
  const summary=<>
    {busy?<LoaderCircle className="spin"/>:<Terminal/>}
    <span>{cli?"来自本机 CLI · 会话快照":busy?(run.status==="queued"&&!phase&&!logs.length?"排队中":"正在处理"):"执行记录"}
      {busy&&current?" · 第 "+current+" 轮":rounds>1?" · "+rounds+" 轮":""}
      {!!count&&" · "+count+" 次工具调用"}</span>
    {failed>0&&<span className="trace-failure">{failed} 次失败</span>}
    <small>{run.model}{run.reasoning_effort&&" · "+effortLabels[run.reasoning_effort]}</small>
  </>
  return <article>
    <div className="question">{run.task}</div>
    {restored&&<div className="restored" role="status"><History/>
      {restored.legacy?"已找回原任务，旧版进度可能不完整":
        `已恢复上次任务 · 已完成 ${restored.rounds} 轮 · ${restored.files} 个工作文件`}
      {restored.partial&&!restored.legacy&&" · 部分文件可能缺失"}
    </div>}
    {rounds>0?<button type="button" className="trace trace-toggle"
      aria-controls={traceId} aria-expanded={expanded} title={expanded?"收起执行记录":"展开执行记录"}
      onClick={()=>toggleTrace(!expanded)}>{summary}<ChevronRight className="trace-arrow"/></button>:
      <div className="trace">{summary}</div>}
    {run.planning&&<Plan logs={logs} id={run.run_id} busy={busy}/>}
    {lost&&<p aria-live="polite">{lost}</p>}
    <div id={traceId} className={expanded&&!busy?"trace-history":undefined}>
        {rows.map(row=>row.user?<div key={row.seq} className="question">{row.text}</div>:
        expanded&&<section key={row.seq} className="step">
          {row.turn&&<small title={row.tokens?"输入 "+row.tokens.toLocaleString()+" tokens":undefined}>第 {row.turn} 轮</small>}
          <div>
            {row.text&&!row.retry&&<Progress text={row.text}/>}
            {row.retry&&<small>交付文件需要重新确认</small>}
            {!!row.tools.length&&<Tools tools={row.tools} busy={busy}/>}
          </div>
        </section>)}
    </div>
    {text&&<Message text={text}/>}
    <RunUsage logs={logs}/>
    {run.error&&<p role="alert">{run.error}</p>}
    {run.status==="succeeded"&&<PublicationCard run={run} value={receipt||run.receipt} auto={autoReview} done={record}/>}
    {run.status==="cancelled"&&<small>已停止</small>}
    {run.recovery?.partial&&<small>{run.recovery.legacy?"旧版记录不完整，仅能恢复原任务、附件和部分进度。":"部分工作文件可能缺失。"}</small>}
    {!!assets.length&&<div className="assets">{assets.map(a=><Delivery key={a.id} file={a} open={open}
      recovered={run.status==="failed"} done={record}/>)}</div>}
  </article>
}
