import {SearchSelect,modelOptions} from "./Select"
import {useEffect,useState} from "react"
import {ArrowDown,ArrowUp,CalendarClock,ChevronRight,Play,Plus,Sparkles,Trash2} from "lucide-react"
import {api,upload,type Features,type Models,type Project,type Thread} from "./api"
import {ScheduleExtensions,type Selection} from "./Extensions"
import {Automations,type Schedule} from "./Automations"
import "./workflows.css"

type Step={title:string;instructions:string;output:string;file:boolean}
type Draft={name:string;steps:Step[];timing?:{frequency:string;weekday:number;clock:string}|null}
type Spec={draft:Draft;source:string|null;project_id:string|null;model:string;extensions:Selection;revision:number}
type History={session_id:string;position:number;total:number;status:string;revision:number;created:string}
type Saved=Spec&{id:string;history:History[]}
type Props={guided?:()=>void;source?:Thread;project:string;projects:Project[];models:Models;features:Features;visit:(id:string)=>Promise<void>}
const emptyStep=():Step=>({title:"",instructions:"",output:"",file:false})
const token=/\{\{([\p{L}\p{N}_-]{1,40})\}\}/gu
const keys=(draft:Draft)=>Array.from(new Set(draft.steps.flatMap(step=>
  Array.from([step.title,step.instructions,step.output].join("\n").matchAll(token),m=>m[1])).filter(k=>k!=="today")))
const states:Record<string,string>={running:"进行中",succeeded:"已完成",failed:"失败",cancelled:"已取消",interrupted:"已中断"}
const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC"

export function Workflows({source,project,projects,models,features,visit,guided}:Props){
  const [mode,show]=useState<"list"|"edit"|"run">(source||guided?"edit":"list")
  const [schedule,plan]=useState<Partial<Schedule>>()
  const [items,list]=useState<Saved[]>([])
  const [busy,lock]=useState(false),[error,warn]=useState("")
  const [prompt,say]=useState(guided?"把 {{主题}} 的会议记录整理成摘要，再提取负责人和截止日期。缺失信息标记为待确认。":"")
  const [id,identify]=useState("")
  const [origin,link]=useState(source?.id||null)
  const [scope,assign]=useState<string|null>(source?.project_id||project||null)
  const [model,choose]=useState(models.chat.default||models.chat.available[0])
  const [draft,replace]=useState<Draft>()
  const [access,allow]=useState<Selection>({skills:[],plugins:[],mcp_tools:[]})
  const [revision,setRevision]=useState(0)
  const [values,fill]=useState<Record<string,string>>({})
  const [budget,limit]=useState(40)
  const [files,attach]=useState<File[]>([])
  const name=(p:string|null)=>p?projects.find(x=>x.id===p)?.name||"已归档项目":"独立会话"
  const params=draft?keys(draft):[]
  const refresh=()=>api<Saved[]>("workflows").then(list)
  useEffect(()=>{
    if(mode!=="list")return
    const load=()=>refresh().catch(e=>warn(String(e)))
    load()
    const timer=setInterval(load,8000)
    return ()=>clearInterval(timer)
  },[mode])
  function go(page:typeof mode){
    warn("");show(page)
    document.querySelector("dialog")?.scrollTo(0,0)
  }
  function open(item?:Saved,run=false){
    identify(item?.id||"");setRevision(item?.revision||0);replace(item?.draft)
    assign(item?item.project_id:project||null);link(item?.source||null)
    choose(item?.model||models.chat.default||models.chat.available[0])
    allow(item?.extensions||{skills:[],plugins:[],mcp_tools:[]})
    fill({});attach([]);limit(40);say("");go(run?"run":"edit")
  }
  async function act(fn:()=>Promise<void>){
    if(busy)return
    lock(true);warn("")
    try{await fn()}catch(e){warn(String(e))}finally{lock(false)}
  }
  function generate(){
    return act(async()=>{
      const next=await api<Draft>("workflows/draft",{prompt,session_id:origin,previous:draft})
      replace(next);say("")
    })
  }
  function save(){
    return act(async()=>{
      const result=await api<{id:string;revision:number}>("workflows"+(id?"/"+id:""),
        {draft,project_id:scope,source:origin,model,extensions:access,revision},id?"PUT":"POST")
      guided?.();identify(result.id);setRevision(result.revision);fill({});attach([]);go("run")
    })
  }
  function changeSteps(steps:Step[]){
    if(draft)replace({...draft,steps})
  }
  function patch(idx:number,update:Partial<Step>){
    if(draft)changeSteps(draft.steps.map((s,i)=>i===idx?{...s,...update}:s))
  }
  function move(idx:number,delta:number){
    if(!draft)return
    const steps=draft.steps.slice()
    const [current]=steps.splice(idx,1)
    steps.splice(idx+delta,0,current)
    changeSteps(steps)
  }
  const render=(text:string)=>text.replace(token,(match,key:string)=>key==="today"?"运行当天":Object.hasOwn(values,key)&&values[key]||match)
  function launch(timed:boolean){
    if(!draft)return
    if(timed){
      const task=draft.steps.map((s,i)=>(i+1)+". "+render(s.title)+"\n"+render(s.instructions)+"\n验收要求　"+render(s.output)+(s.file?"（交付文件）":"")).join("\n\n")
      plan({name:draft.name,task,budget,timezone,project_id:scope,...draft.timing,workflow:{id,revision,values}})
      return
    }
    return act(async()=>{
      const file_ids=await upload(files)
      const result=await api<{session_id:string}>("workflows/"+id+"/run",{values,timezone,revision,budget,file_ids})
      await visit(result.session_id)
    })
  }
  if(schedule)return <Automations initial={schedule} project={project} projects={projects} visit={visit} extensions={features.extensions}/>
  return <div className="panel flows">
    {mode!=="list"&&<div className="row"><button disabled={busy} onClick={()=>go("list")}>‹ 全部工作流</button>
      <small>{mode==="run"?"已保存 · v"+revision:revision?"编辑 v"+revision:"新建草稿"}</small></div>}
    {error&&<p role="alert">{error}</p>}
    {mode==="list"&&<>
      <div className="row"><button className="accent" onClick={()=>open()}><Plus/>新建工作流</button>
        <small>共 {items.length} 个</small></div>
      <p>描述要重复的工作，或打开已有会话，选择「生成工作流」。每次运行会创建独立会话。</p>
      {items.map(item=><section key={item.id}>
        <div className="row"><strong>{item.draft.name}</strong><small>v{item.revision} · {name(item.project_id)}</small></div>
        <ol>{item.draft.steps.map((s,i)=><li key={i}>{s.title}</li>)}</ol>
        <div className="row">
          <button disabled={busy} onClick={()=>open(item,true)} className="accent"><Play/>运行或定时</button>
          <button disabled={busy} onClick={()=>open(item)}>编辑</button>
          {item.source&&<button onClick={()=>act(()=>visit(item.source!))}>来源会话</button>}
          <button disabled={busy} onClick={()=>confirm("删除工作流及其版本？已运行的会话会保留。")&&act(async()=>{
            await api("workflows/"+item.id,{},"DELETE");await refresh()
          })}>删除</button>
        </div>
        {item.history.length>0&&<details open={item.history[0].status==="running"}>
          <summary>最近运行 · {states[item.history[0].status]}</summary>
          {item.history.map(h=><button key={h.session_id} onClick={()=>act(()=>visit(h.session_id))}>
            {new Date(h.created).toLocaleString()} · v{h.revision} · {h.position}/{h.total} · {states[h.status]}<ChevronRight/></button>)}
        </details>}
      </section>)}
    </>}
    {mode==="edit"&&<fieldset disabled={busy}>
      <label>{origin?"从对话提取步骤":"用自然语言描述工作流"}
        <textarea maxLength={4000} value={prompt} onChange={e=>say(e.target.value)}
          placeholder={draft?"例如，先检查缺失值，最后新增一步制作 PPT。":origin?"可选，说明要保留哪些要求、哪些内容做成参数。":"例如，每周一 9 点汇总上周销售，按地区生成一页周报。"}/></label>
      <p>{origin&&"将最近 10 轮的问题、补充要求和回答摘录交给默认模型。不会复制原附件或授权。"}生成草稿会消耗模型额度，保存时不会执行。</p>
      <div className="row">
        <button className="accent" disabled={(!origin||!!draft)&&!prompt.trim()} onClick={generate}>
          <Sparkles/>{busy?"处理中…":draft?"按说明修改草稿":"生成草稿"}</button>
        {!draft&&<button onClick={()=>replace({name:"",steps:[emptyStep()]})}>手动编写</button>}
      </div>
      {draft&&<form onSubmit={e=>{e.preventDefault();save()}}>
        <label>工作流名称<input required maxLength={160} value={draft.name} onChange={e=>replace({...draft,name:e.target.value})}/></label>
        <div className="schedule-fields">
          <div className="select-field">所属项目<SearchSelect label="所属项目" disabled={!!origin||!!id} value={scope||""}
            options={[{value:"",label:"独立会话"},...projects.filter(p=>!p.archived||p.id===scope).map(p=>({value:p.id,label:p.name}))]}
            choose={v=>assign(v||null)}/></div>
          <div className="select-field">执行模型<SearchSelect label="执行模型" options={modelOptions(models.chat.available)}
            value={model} choose={choose}/></div>
        </div>
        <p>在步骤中写入 {"{{地区}}"} 等参数，运行前再填写。{"{{today}}"} 自动取运行当天。每步都能使用前面步骤的回答和交付文件。</p>
        {draft.steps.map((step,i)=><div className="flow-step" key={i}>
          <div className="row"><b>第 {i+1} 步</b>
            <button type="button" title="上移" disabled={!i} onClick={()=>move(i,-1)}><ArrowUp/></button>
            <button type="button" title="下移" disabled={i===draft.steps.length-1} onClick={()=>move(i,1)}><ArrowDown/></button>
            <button type="button" title="移除步骤" disabled={draft.steps.length===1} onClick={()=>changeSteps(draft.steps.filter((_,j)=>j!==i))}><Trash2/></button>
          </div>
          <label>步骤名称<input required maxLength={160} value={step.title} onChange={e=>patch(i,{title:e.target.value})}/></label>
          <label>操作说明<textarea required maxLength={3500} value={step.instructions} onChange={e=>patch(i,{instructions:e.target.value})}/></label>
          <label>验收要求<input required maxLength={600} value={step.output} onChange={e=>patch(i,{output:e.target.value})}/></label>
          <label><input type="checkbox" checked={step.file} onChange={e=>patch(i,{file:e.target.checked})}/>必须交付文件</label>
        </div>)}
        <div className="row"><button type="button" disabled={draft.steps.length>=8} onClick={()=>changeSteps([...draft.steps,emptyStep()])}>
          <Plus/>添加步骤</button><small>参数　{params.join(" · ")||"无"}</small></div>
        {features.extensions&&<ScheduleExtensions value={access} change={allow}/>}
        <small>{scope&&"执行时会读取此项目的共享资料和指令。"}请检查内容和授权。已有定时计划将继续用已确认的版本。</small>
        <button className="solid">保存工作流</button>
      </form>}
    </fieldset>}
    {mode==="run"&&draft&&<form onSubmit={e=>{
      e.preventDefault();launch((e.nativeEvent as SubmitEvent).submitter?.getAttribute("value")==="schedule")
    }}>
      <h3>{draft.name}</h3>
      <small>{name(scope)} · {model} · {draft.steps.length} 步</small>
      {params.map(k=><label key={k}>{k}<input required maxLength={1000} value={Object.hasOwn(values,k)?values[k]:""} onChange={e=>fill({...values,[k]:e.target.value})}/></label>)}
      <ol className="flow-preview">{draft.steps.map((s,i)=><li key={i}>
        <strong>{render(s.title)}</strong><p>{render(s.instructions)}</p><small>{s.file?"文件交付":"验收"} · {render(s.output)}</small>
      </li>)}</ol>
      <small>扩展　{[...access.skills,...access.plugins,...access.mcp_tools].join(" · ")||"未选择"}</small>
      <label>每步模型轮次上限<input type="number" min="1" max="300" required value={budget} onChange={e=>limit(+e.target.value)}/></label>
      {features.workspace&&<label>本次运行的附件<input type="file" multiple onChange={e=>attach(Array.from(e.target.files||[]))}/></label>}
      <p>{scope&&"执行时会读取项目共享资料。"}每一步都会使用模型额度。定时计划固定版本和参数，不携带临时附件。</p>
      <div className="row">
        <button type="button" disabled={busy} onClick={()=>go("edit")}>编辑步骤</button>
        <button type="submit" value="schedule" disabled={busy||files.length>0}><CalendarClock/>设为定时任务</button>
        <button type="submit" value="now" className="solid" disabled={busy}><Play/>立即运行</button>
      </div>
    </form>}
    {error&&mode!=="list"&&<small>{error}</small>}
  </div>
}
