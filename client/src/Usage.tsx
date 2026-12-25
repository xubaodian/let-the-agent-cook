import {useEffect,useState} from "react"
import {ArrowUpRight,ChartNoAxesColumn,RotateCw} from "lucide-react"
import {api,type Log} from "./api"
import "./usage.css"

type Count=number|null
export type Counters={input:Count;output:Count;cached:Count;reasoning:Count;total:Count;provider:string;api:string;transport?:string;continued:boolean}
type Row=Omit<Counters,"continued">&{partial:Count;model:string;calls:number;continued:number;cacheInput:number;cacheCalls:number;totalCalls:number}
const fmt=(n:Count)=>n==null?"未提供":n.toLocaleString("zh-CN")
const routes:Record<string,string>={openai:"OpenAI API",chatgpt:"ChatGPT",openrouter:"OpenRouter"}
function summarize(rows:Row[]){
  const sum=(key:"input"|"output"|"cached"|"reasoning"|"total"|"partial")=>
    rows.reduce<Count>((v,r)=>r[key]==null?v:(v||0)+r[key],null)
  const count=(key:"calls"|"totalCalls"|"cacheCalls"|"cacheInput"|"continued")=>rows.reduce((n,r)=>n+r[key],0)
  const cached=sum("cached"),base=count("cacheInput")
  const total=sum("total"),partial=sum("partial")
  const minimum=total===null&&partial===null?null:(total||0)+(partial||0)
  const incomplete=count("totalCalls")<count("calls")
  return {label:(minimum!==null&&incomplete?"≥ ":"")+fmt(minimum),input:sum("input"),output:sum("output"),reasoning:sum("reasoning"),cached,
    base,calls:count("calls"),totalCalls:count("totalCalls"),cacheCalls:count("cacheCalls"),continued:count("continued"),
    rate:base>0&&cached!=null?(100*cached/base).toFixed(1)+"%":"未提供"}
}
function ImageUsage({rows}:{rows:Row[]}){
  const images=rows.filter(row=>row.api==="images")
  if(!images.length)return null
  return <div className="image-usage">
    <b>图片生成 · {images.reduce((n,r)=>n+r.calls,0)} 张</b>
    {images.map((r,i)=><small key={i}>
      {routes[r.provider]||r.provider} · {r.model} · {r.calls} 张 · {r.total==null&&r.partial==null?"未返回 Token":summarize([r]).label+" Token"}
    </small>)}
  </div>
}
function Stats({rows}:{rows:Row[]}){
  const s=summarize(rows)
  return <>
    <div className="usage-metrics">
      <span>对话 Token<b>{s.label}</b></span>
      <span>输入<b>{fmt(s.input)}</b></span>
      <span>输出<b>{fmt(s.output)}</b></span>
      <span>缓存命中率<b>{s.rate}</b></span>
    </div>
    <div className="usage-sub">
      <span>缓存读取 {fmt(s.cached)}{s.cacheCalls>0?" / "+fmt(s.base):""}</span><span>推理 {fmt(s.reasoning)}</span>
      <span>增量续接 {s.continued} / {s.calls} 次</span>
    </div>
    {(s.cacheCalls<s.calls||s.totalCalls<s.calls)&&<small>共 {s.calls} 次调用，{s.totalCalls} 次返回总量，{s.cacheCalls} 次返回缓存数据。缺少总量时只累加已知部分。</small>}
  </>
}
const protocol=(row:Row)=>[routes[row.provider]||"历史记录",row.api==="responses"?
  row.transport==="websocket"?"Responses · WebSocket":"Responses · HTTP":row.api==="chat_completions"?"Chat Completions":""].filter(Boolean).join(" · ")
export function RunUsage({logs}:{logs:Log[]}){
  const rows=logs.flatMap(({type,data})=>{
    if(type!=="model.finished"&&type!=="context.usage"&&type!=="image.usage")return []
    const u=data.usage
    if(!u?.provider&&!data.prompt_tokens)return []
    const input=u?.input??data.prompt_tokens??null
    return [{input,output:u?.output??null,total:u?.total??null,reasoning:u?.reasoning??null,cached:u?.cached??null,
      partial:u?.total==null&&input!=null?input:null,model:data.model||"",provider:u?.provider||"",api:u?.api||"",transport:u?.transport,
      continued:Number(!!u?.continued),calls:1,totalCalls:Number(u?.total!=null),
      cacheInput:u?.cached!=null?input||0:0,cacheCalls:Number(u?.cached!=null)}]
  })
  if(!rows.length)return null
  const text=rows.filter(row=>row.api!=="images")
  const s=summarize(text)
  return <details className="run-usage">
    <summary><ChartNoAxesColumn/>{text.length?s.label+" Token · 缓存命中 "+s.rate:"任务用量"}
      {rows.length>text.length&&" · 生图 "+(rows.length-text.length)+" 张"}</summary>
    {!!text.length&&<>
      <Stats rows={text}/>
      <small>{Array.from(new Set(text.map(protocol))).join(" / ")} · 包含子任务和上下文压缩</small>
    </>}
    <ImageUsage rows={rows}/>
  </details>
}

const ranges=["今天","近 7 天","当前会话","全部"] as const
export function Usage({session,managePlan}:{session:string;managePlan?:()=>void}){
  const [range,pick]=useState<typeof ranges[number]>("今天")
  const [rows,set]=useState<Row[]>()
  const [revision,refresh]=useState(0)
  const [error,warn]=useState("")
  useEffect(()=>{
    let alive=true
    const query=new URLSearchParams()
    if(range==="当前会话")query.set("session",session)
    if(range==="今天"||range==="近 7 天"){
      const date=new Date()
      date.setHours(0,0,0,0)
      if(range==="近 7 天")date.setDate(date.getDate()-6)
      query.set("since",date.toISOString())
    }
    set(undefined);warn("")
    api<Row[]>("usage?"+query).then(list=>{
      if(!Array.isArray(list))throw Error()
      if(alive)set(list)
    }).catch(()=>{if(alive)warn("无法读取用量，请刷新或检查运行服务版本。")})
    return ()=>{alive=false}
  },[session,range,revision])
  const text=rows?.filter(row=>row.api!=="images")||[]
  return <div className="usage-panel">
    <div className="usage-ranges">{ranges.map(name=><button key={name} aria-pressed={name===range}
      disabled={name==="当前会话"&&!session} onClick={()=>pick(name)}>{name}</button>)}
      <button title="刷新用量" onClick={()=>refresh(v=>v+1)}><RotateCw/></button>
    </div>
    {managePlan&&<button className="manage-plan" onClick={managePlan}>管理 ChatGPT 套餐用量 <ArrowUpRight/></button>}
    {error?<p role="alert">{error}</p>:!rows?<small>正在读取用量…</small>:!rows.length?<p>这个范围内还没有可用的调用记录。</p>:<>
      {!!text.length&&<Stats rows={text}/>}
      <ImageUsage rows={rows}/>
      {!!text.length&&<h4>按模型和接入方式</h4>}
      {text.map((r,i)=><details key={i} className="usage-model">
        <summary><span><b>{r.model||"未记录模型"}</b><small>{protocol(r)} · {r.calls} 次</small></span>
          <span>{summarize([r]).label}{r.total!=null||r.partial!=null?" Token":""}<small>命中 {summarize([r]).rate}</small></span></summary>
        <Stats rows={[r]}/>
      </details>)}
    </>}
    <small>按设备时区汇总当前服务中有记录的模型调用。全部会话统计包含后台记忆整理。缓存命中率按返回缓存数据的调用计算，使用缓存读取量除以对应输入量。缓存包含在输入中，推理包含在输出中。</small>
    <small>图片生成单独统计，不计入对话 Token 和缓存命中率。未返回用量的中断请求和其他客户端用量不在统计内。套餐剩余额度及费用以服务商为准。</small>
  </div>
}
