import {SearchSelect} from "./Select"
import {useEffect,useState,useRef} from "react"
import {Bell,CalendarClock,ChevronRight,Play,Plus} from "lucide-react"
import {ScheduleExtensions,type Selection} from "./Extensions"
import {api,type Project} from "./api"

export type Schedule={
  workflow?:{id:string;revision:number;values:Record<string,string>}|null
  extensions?:Selection|null
  id:string; name:string; task:string; project_id:string|null; frequency:string; timezone:string;
  clock:string; weekday:number; day:string|null; enabled:boolean; budget:number; due:string|null
  history:{id:string;session_id:string;created_at:string;status:string}[]
}
export type Mail={id:string;title:string;message:string;seen:number;session_id?:string;created_at:string;kind:string}
const when=(s:string)=>new Date(s).toLocaleString(undefined,{dateStyle:"short",timeStyle:"short"})

function desktopNotice(updates:Mail[],open:()=>void){
  if(!updates.length||!("Notification" in window)||Notification.permission!=="granted"||
     localStorage.getItem("cook.alert")!=="yes")return
  // Previews are separately opted in. Do not expose unrelated task output or approval bodies.
  const previews=localStorage.getItem("cook.alert.preview")==="yes"?
    updates.filter(i=>i.kind==="match"):[]
  const compact=(s:string,max:number)=>s.replace(/[\s\u202a-\u202e\u2066-\u2069]+/g," ").trim().slice(0,max)
  const first=previews[0]
  const title=first?"Agent Cook · "+compact(first.message.split("\n")[0],60):"Agent Cook"
  const body=first?compact(first.title,55)+"\n"+compact(first.message.split("\n").slice(1).join(" "),100)+
    (updates.length>1?" · 另有 "+(updates.length-1)+" 条动态":""):
    "有 "+updates.length+" 条新动态，请打开收件箱查看。"
  const alert=new Notification(title,{body})
  alert.onclick=()=>{
    alert.close()
    if(window.cook)void window.cook.call({action:"showInbox"}).catch(()=>window.focus())
    else window.focus()
    open()
  }
}

export function useInbox(enabled:boolean,open:()=>void){
  const [items,set]=useState<Mail[]>([])
  const [issue,fail]=useState("")
  const last=useRef<Set<string>|null>(null)
  async function refresh(){
    try {
      const rows=await api<Mail[]>("inbox")
      const updates=rows.filter(i=>!i.seen&&!last.current?.has(i.id))
      const initialized=!!last.current
      last.current=new Set(rows.map(i=>i.id))
      set(rows);fail("")
      if(initialized){
        try{desktopNotice(updates,open)}catch{fail("系统未能显示桌面通知，请检查通知权限。")}
      }
    }catch{fail("收件箱连接中断，正在重试")}
  }
  useEffect(()=>{
    if(!enabled)return
    refresh()
    const id=setInterval(refresh,12000)
    return ()=>clearInterval(id)
  },[enabled])
  return {items,refresh,issue}
}

type Visit=(id:string)=>Promise<void>
export function DesktopAlerts(){
  const [enabled,toggle]=useState("Notification" in window&&Notification.permission==="granted"&&localStorage.getItem("cook.alert")==="yes")
  const [preview,show]=useState(localStorage.getItem("cook.alert.preview")==="yes")
  const [error,warn]=useState("")
  async function alerts(){
    warn("")
    try{
      if(!enabled&&await Notification.requestPermission()!=="granted")return warn("请在系统设置中允许通知。")
      localStorage.setItem("cook.alert",enabled?"no":"yes")
      toggle(!enabled)
    }catch{warn("无法设置桌面通知，请检查系统权限。")}
  }
  if(!("Notification" in window))return <small>当前环境不支持桌面通知，请在收件箱查看。</small>
  return <div className="desktop-alerts">
    <div className="row"><strong><Bell/>桌面通知</strong>
      <button className={enabled?"":"accent"} onClick={alerts}>{enabled?"关闭桌面通知":"开启桌面通知"}</button>
    </div>
    {enabled?<label><input type="checkbox" checked={preview} onChange={e=>{
      localStorage.setItem("cook.alert.preview",e.target.checked?"yes":"no")
      show(e.target.checked)
    }}/>显示智能筛选的来源、标题和摘要（锁屏时也可能显示）</label>:
      <small>开启后，应用运行期间会在这台设备上提示新动态。</small>}
    {error&&<p role="alert">{error}</p>}
  </div>
}

export function Inbox({data,visit,follow}:{data:ReturnType<typeof useInbox>;visit:Visit;follow:()=>void}){
  const [error,warn]=useState("")
  async function read(item:Mail){
    try{
      await api("inbox/"+item.id+"/read",{})
      await data.refresh()
      if(["goal","follow","match"].includes(item.kind))follow()
      else if(item.session_id)await visit(item.session_id)
    }catch(e){warn(String(e))}
  }
  return <div className="panel">
    <DesktopAlerts/>
    {(error||data.issue)&&<p role="alert">{error||data.issue}</p>}
    {!data.items.length&&<p>定时任务完成后，结果会出现在这里。</p>}
    {data.items.map(i=><section key={i.id}>
      <div className="row"><b>{!i.seen&&<i/>} {i.title}</b><small>{when(i.created_at)}</small></div>
      <p>{i.message}</p>
      {(i.kind!=="task"||i.session_id||!i.seen)&&<button onClick={()=>read(i)}>{i.kind!=="task"?"查看个人助理":i.session_id?"查看会话":"标为已读"}<ChevronRight/></button>}
    </section>)}
  </div>
}

const defaults={frequency:"weekdays",timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,
  clock:"09:00",weekday:0,day:null,enabled:true,name:"",task:"",budget:40,project_id:null}
const labels:Record<string,string>={once:"仅一次",daily:"每天",weekdays:"工作日",weekly:"每周"}
export function Automations({projects,visit,project,extensions,initial,guided}:{guided?:()=>void;initial?:Partial<Schedule>;extensions?:boolean;projects:Project[];visit:Visit;project:string}){
  const [rows,list]=useState<Schedule[]>([])
  const [edit,change]=useState<Partial<Schedule>|undefined>(initial?{...defaults,...initial}:undefined)
  const [error,warn]=useState("")
  const [busy,lock]=useState(false)
  function refresh(){return api<Schedule[]>("schedules").then(list).catch(e=>warn(String(e)))}
  useEffect(()=>{refresh();const id=setInterval(refresh,10000);return ()=>clearInterval(id)},[])
  async function run(path:string,method:string,body:unknown={}){
    if(busy)return
    lock(true);warn("")
    try{await api("schedules"+path,body,method);if(!path&&method==="POST")guided?.();change(undefined);await refresh()}
    catch(e){warn(String(e))}finally{lock(false)}
  }
  function save(s:Partial<Schedule>){
    const {history,due,id,...body}=s
    return run(id?"/"+id:"",id?"PUT":"POST",body)
  }
  const field=(key:keyof Schedule,value:unknown)=>change({...edit,[key]:value})
  return <div className="panel">
    {error&&<p role="alert">{error}</p>}
    {edit?<form className="schedule" onSubmit={e=>{e.preventDefault();save(edit)}}>
      <label>任务名称<input required maxLength={160} value={edit.name} onChange={e=>field("name",e.target.value)}/></label>
      {edit.workflow&&<p>使用工作流 v{edit.workflow.revision} 的步骤、模型、扩展和参数。后续编辑不会改变此计划。服务需保持运行。</p>}
      <label>任务说明<textarea required readOnly={!!edit.workflow} value={edit.task} onChange={e=>field("task",e.target.value)}
        placeholder="例如，整理过去一天的 AI 推理框架发布动态，附上来源。"/></label>
      <div className="select-field">所属项目<SearchSelect label="所属项目" disabled={!!edit.workflow}
        options={[{value:"",label:"独立会话"},...projects.filter(p=>!p.archived||p.id===edit.project_id).map(p=>({value:p.id,label:p.name}))]}
        value={edit.project_id||""} choose={v=>field("project_id",v||null)}/></div>
      <div className="schedule-fields">
        <label>频率<select value={edit.frequency} onChange={e=>field("frequency",e.target.value)}>
          {Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        {edit.frequency==="once"&&<label>日期<input required type="date" value={edit.day||""} onChange={e=>field("day",e.target.value)}/></label>}
        {edit.frequency==="weekly"&&<label>星期<select value={edit.weekday} onChange={e=>field("weekday",+e.target.value)}>
          {Array.from("一二三四五六日").map((d,i)=><option key={d} value={i}>周{d}</option>)}</select></label>}
        <label>运行时间<input required type="time" value={edit.clock} onChange={e=>field("clock",e.target.value)}/></label>
      </div>
      <div className="schedule-fields"><label>时区<input required value={edit.timezone} onChange={e=>field("timezone",e.target.value)}/></label>
        <label>{edit.workflow?'每步模型轮次上限':'主循环轮次上限'}<input required type="number" min="1" max="300" value={edit.budget} onChange={e=>field("budget",+e.target.value)}/></label></div>
      {extensions&&!edit.workflow&&<ScheduleExtensions value={edit.extensions} change={v=>field("extensions",v)}/>}
      <div className="row schedule-actions">
        <label><input type="checkbox" checked={edit.enabled} onChange={e=>field("enabled",e.target.checked)}/>启用计划</label>
        <button type="button" onClick={()=>change(undefined)}>返回</button><button disabled={busy} className="solid">保存计划</button>
      </div>
    </form>:<>
      <button className="accent" onClick={()=>change({...defaults,project_id:project||null})}><Plus/>新建定时任务</button>
      <p>每次运行会新建会话。客户端可关闭，服务需保持运行。</p>
      {rows.map(s=><section key={s.id}>
        <b>{s.name}</b>{s.workflow?<details><summary>工作流 v{s.workflow.revision} · 查看步骤</summary><p>{s.task}</p></details>:<p>{s.task}</p>}
        <small><CalendarClock/> {labels[s.frequency]} {s.clock} · {s.timezone}</small>
        <p>{s.due?"下次运行（本地时间） "+when(s.due):"未启用"}</p>
        <div className="row">
          <button disabled={busy} onClick={()=>run("/"+s.id+"/run","POST")}><Play/>立即运行</button>
          <button onClick={()=>change(s)}>编辑</button>
          <button disabled={busy} onClick={()=>save({...s,enabled:!s.enabled})}>{s.enabled?"暂停":"启用"}</button>
          <button disabled={busy} onClick={()=>confirm("删除定时计划？历史会话将保留。")&&run("/"+s.id,"DELETE")}>删除</button>
        </div>
        {!!s.history.length&&<details><summary>最近运行</summary>{s.history.map(h=>
          <button key={h.id} onClick={()=>visit(h.session_id).catch(e=>warn(String(e)))}>{when(h.created_at)} · {h.status} <ChevronRight/></button>)}</details>}
      </section>)}
    </>}
  </div>
}
