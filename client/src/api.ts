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

// One cursor per mounted run. A disconnected client never resubmits the task.
export async function stream(id:string, signal:AbortSignal, receive:(batch:Log[])=>void,
                             retrying:(error:string)=>void, live=true) {
  let cursor = 0, delay = 500
  while (!signal.aborted) {
    try {
      const r = await request("runs/"+id+"/events",{headers:{"Last-Event-ID":String(cursor)},signal})
      const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ""
      retrying("")
      for (;;) {
        const {done,value} = await reader.read()
        if (done) return
        const records = (buffer+value).replaceAll("\r\n","\n").split("\n\n")
        buffer = records.pop()!
        const batch:Log[] = []
        for (const record of records) {
          const line = record.split("\n").find(l=>l.startsWith("data:"))
          if (!line) continue
          const entry:Log = JSON.parse(line.slice(5))
          if (entry.seq > cursor) { batch.push(entry); cursor=entry.seq }
        }
        if (batch.length) {receive(batch); delay=500}
      }
    } catch (e) {
      if (signal.aborted) return
      if(!live){retrying("历史进度暂时无法加载");return}
      retrying("正在恢复连接 · 已收到 " + cursor + " 条事件")
      await new Promise(resolve=>setTimeout(resolve,delay))
      delay=Math.min(delay*2,10000)
    }
  }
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
