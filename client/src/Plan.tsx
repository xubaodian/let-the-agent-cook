import {useState} from "react"
import {api,type Log} from "./api"

const names={waiting:"等待依赖",blocked:"受阻",queued:"排队",ready:"待处理",running:"执行中",done:"完成",cancelled:"已取消",failed:"失败"}
export function Plan({logs,id,busy}:{logs:Log[];id:string;busy:boolean}){
  const [error,warn]=useState("")
  const board=logs.findLast(e=>e.type==="team.updated")?.data
  if(!board?.steps)return null
  const messages=logs.filter(e=>e.type==="team.message")
  async function act(step:string,action:string){
    try{warn("");await api("runs/"+id+"/team/"+step+"/"+action,{})}catch(e){warn(String(e))}
  }
  return <div className="plan">
    <div className="row"><b>执行计划</b><small>{board.steps.filter(s=>s.status==="done").length} / {board.steps.length} 完成</small>
      {busy&&<small>子任务剩余 {board.remaining} 轮</small>}</div>
    {board.steps.map(s=><div className="plan-step" key={s.id}>
      <details>
        <summary><b>{s.owner==="lead"?"主助理":s.id}</b> · {s.task}
        <small>　{!busy&&["waiting","queued","running","ready"].includes(s.status)?"已中断":names[s.status]}</small></summary>
        <small>{s.id} · {s.owner}{s.attempts>0&&" · 第 "+s.attempts+" 次"}
          {s.after.length>0&&" · 依赖 "+s.after.join(", ")}</small>
        <p>{s.result}</p>{s.files.map(f=><small key={f}>{f}</small>)}
      </details>
      {busy&&s.status!=="done"&&(["failed","cancelled"].includes(s.status)?
        <button onClick={()=>act(s.id,"retry")}>重试</button>:<button onClick={()=>act(s.id,"cancel")}>取消</button>)}
    </div>)}
    {messages.length>0&&<details><summary>协作消息 · {messages.length}</summary>
      {messages.map(m=><p key={m.seq}>{m.data.from} → {m.data.to}　{m.data.text}</p>)}</details>}
    {board.verified&&<p><b>验收检查</b>　{board.verified}</p>}
    {error&&<p role="alert">{error}</p>}
  </div>
}
