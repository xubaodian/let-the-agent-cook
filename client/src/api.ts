export type Project = {id:string; name:string; instructions:string; archived:number}
export type Thread = {directory?:string; revision?:number; id:string; name:string; project_id:string|null; archived:number}
export type Artifact = {id:string; path:string; media_type:string}
export type Asset = Artifact & {run:string; name:string; version:number}
export type PublicationRequest={action:"publish"|"gallery";title:string;slug:string;artifact?:string;existing?:boolean;url?:string}
export type Recovery = {source:string; rounds:number; files:number; partial:boolean; legacy?:boolean}
export type Run = {recovery?:Recovery; restored?:Recovery; reasoning_effort?:string;publication?:PublicationRequest;receipt?:import("./Publish").Receipt;planning?:boolean;origin?:string; run_id:string; status:string; task:string; model:string; text:string; error:string; artifacts:Artifact[]}
export type PlanStep={id:string;owner:string;task:string;status:"waiting"|"blocked"|"queued"|"ready"|"running"|"done"|"cancelled"|"failed";after:string[];attempts:number;result:string;files:string[]}
export type Log = {seq:number; run_id?:string; type:string; parent_run_id?:string; timestamp:string; data:Partial<Recovery>&{
  usage?:import("./Usage").Counters;model?:string;steps?:PlanStep[]; remaining?:number; verified?:string; from?:string; to?:string; name?:string; tool_call_id?:string; is_error?:boolean; turn?:number; text?:string; prompt_tokens?:number;
}}
export type Models = Record<"chat"|"image",{default:string|null; available:string[]}>
export type Features = {image_opt_out?:boolean;workflows?:boolean;planning?:boolean;memory?:boolean; projects?:boolean; extensions?:boolean; workspace:boolean; sandbox:string; skills?:string[]; plugins?:string[]; mcp?:string[]; search:boolean}

export const remoteDesktop=location.protocol==="cook:"&&location.hostname==="remote"
export async function request(path:string, init:RequestInit = {}) {
  const headers = new Headers(init.headers)
  if(!window.cook&&!remoteDesktop)headers.set("Authorization","Bearer " + sessionStorage.getItem("cook.token"))
  const r = await fetch("/v1/" + path,{...init, headers, redirect:"error", cache:"no-store"})
  if (!r.ok) {
    const error = await r.json().catch(()=>({}))
    const message = typeof error.detail === "string" ? error.detail : error.detail?.[0]?.msg
    throw Error(r.status === 401 ? "连接令牌无效，请重新连接。" : message || "服务请求失败 · " + r.status)
  }
  return r
}
export async function api<T>(path:string, body?:unknown, method="POST", key?:string):Promise<T> {
  const headers:Record<string,string> = {"Content-Type":"application/json"}
  if (key) headers["Idempotency-Key"] = key
  return (await request(path, body === undefined ? {} : {method,headers,body:JSON.stringify(body)})).json()
}
export const active = (r:Run)=> ["running","queued"].includes(r.status)
export function versions(runs:Run[]) {
  const counts = new Map<string,number>()
  return runs.flatMap(run=>run.artifacts.map(a=>{
    const name = a.path.split("/").slice(2).join("/") || a.path.split("/").pop()!
    const version = (counts.get(name) || 0)+1
    counts.set(name,version)
    return {...a, name, run:run.run_id, version}
  }))
}

const terminals=new Set(["run.completed","run.cancelled","run.failed","run.interrupted"])
type Subscription={
  after:number; live:boolean; receive:(batch:Log[])=>void
  retrying:(message:string)=>void; refresh:()=>void
}

// Only an observed root terminal event ends a live subscription. A transport EOF
// may be a short desktop batch, a dropped connection, or a closed proxy.
export async function stream(id:string,signal:AbortSignal,options:Subscription){
  const {live,receive,retrying,refresh}=options
  const finite=live&&location.protocol==="cook:"
  let cursor=options.after, delay=500
  while(!signal.aborted){
    const attempt=new AbortController()
    const connection=AbortSignal.any([signal,attempt.signal])
    // The service sends heartbeats every 15s, including while a model is silent.
    const expire=()=>attempt.abort()
    let timer=setTimeout(expire,35000)
    let reader:ReadableStreamDefaultReader<string>|undefined
    let wait=delay
    try{
      const r=await request("runs/"+id+"/events"+(finite?"?follow=false":""),{
        headers:{"Last-Event-ID":String(cursor)},signal:connection
      })
      reader=r.body!.pipeThrough(new TextDecoderStream(),{signal:connection}).getReader()
      const previous=cursor
      let buffer=""
      retrying("")
      for(;;){
        const {done,value}=await reader.read()
        if(connection.aborted)throw connection.reason
        if(done)break
        clearTimeout(timer)
        timer=setTimeout(expire,35000)
        const records=(buffer+value).replaceAll("\r\n","\n").split("\n\n")
        buffer=records.pop()!
        const batch:Log[]=[]
        let next=cursor
        for(const record of records){
          const line=record.split("\n").find(l=>l.startsWith("data:"))
          if(!line)continue
          const entry:Log=JSON.parse(line.slice(5))
          if(entry.seq>next){batch.push(entry);next=entry.seq}
        }
        if(batch.length){
          receive(batch)
          cursor=next
          delay=500
          if(batch.some(e=>!e.parent_run_id&&terminals.has(e.type)))return true
        }
      }
      if(!live)return true
      if(finite){
        // A single read can return at most 128 events. Drain a backlog immediately.
        const count=cursor-previous
        wait=count>=128?0:count?200:600
        delay=500
      }else{
        refresh()
        throw Error("Event stream ended early")
      }
    }catch{
      if(signal.aborted)return false
      if(!live){retrying("历史进度暂时无法加载");return false}
      retrying("正在恢复连接 · 已收到 "+cursor+" 条事件")
      wait=delay
      delay=Math.min(delay*2,10000)
    }finally{
      clearTimeout(timer)
      attempt.abort()
      void reader?.cancel().catch(()=>{})
    }
    if(wait&&!signal.aborted)await new Promise<void>(resolve=>{
      const timer=setTimeout(done,wait)
      function done(){clearTimeout(timer);signal.removeEventListener("abort",done);resolve()}
      signal.addEventListener("abort",done,{once:true})
    })
  }
  return false
}
export async function upload(files:File[]) {
  const ids:string[]=[]
  for(const file of files) {
    const name = file.webkitRelativePath || file.name
    const r = await request("files?name="+encodeURIComponent(name),{method:"POST",body:file})
    ids.push((await r.json()).file_id)
  }
  return ids
}
