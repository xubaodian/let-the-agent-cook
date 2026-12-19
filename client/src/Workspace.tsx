import {SearchSelect,modelOptions} from "./Select"
import {Memories} from "./Memories"
import {useEffect,useState} from "react"
import {ArrowUpRight, CheckCircle2, FolderOpen, Play, Plus} from "lucide-react"
import {api,upload,type Features,type Project,type Thread} from "./api"
import {call,desktop} from "./Setup"
import "./workspace.css"

const states={backlog:"待安排",todo:"待执行",running:"执行中",review:"待验收",blocked:"受阻",done:"已完成",cancelled:"已取消"}
type Card={id:string;title:string;details:string;status:keyof typeof states;goal_id:string|null;session_id:string|null;run_id:string|null}
type Config={paths:string[];directory:string;model:string;file_ids:string[]}
type Home={sequences?:{goal:string;run_id:string}[];tasks:Card[];goals:{id:string;text:string;deadline:string|null}[];local:boolean;config:Config
  inputs:{id:string;name:string}[];deliveries:{session_id:string;name:string;path:string}[];schedules:{id:string;name:string;due:string}[]}
type Props={project:Project;features:Features;threads:Thread[];models:string[];jump:(id:string)=>void
  choose:(model:string)=>void;dialog:(name:string)=>void;edit:()=>void}

export function Workspace({project,features,threads,models,jump,choose,dialog,edit}:Props){
  const [planning,plan]=useState(false)
  const [roadmap,preview]=useState<{goal:string;steps:{title:string;details:string}[]}>()
  const url="projects/"+project.id
  const [data,set]=useState<Home>(), [tab,show]=useState("概览"), [error,warn]=useState("")
  const [loading,busy]=useState(false),[card,editCard]=useState<Card>(),[cfg,config]=useState<Config>()
  const [paths,list]=useState<string[]>([]), [filter,search]=useState("")
  const readOnly=!!project.archived
  const refresh=()=>api<Home>(url+"/home").then(set)
  useEffect(()=>{
    let live=true
    api<Home>(url+"/home").then(d=>{if(live){set(d);config(d.config);if(d.config.model&&models.includes(d.config.model))choose(d.config.model)}})
      .catch(e=>{if(live)warn(e.message)})
    return ()=>{live=false}
  },[url])
  const live=!!data?.sequences?.length||data?.tasks.some(t=>t.status==="running")
  useEffect(()=>{if(live){const t=setInterval(()=>refresh().catch(e=>warn(e.message)),3000);return ()=>clearInterval(t)}},[live])
  async function act(fn:()=>Promise<unknown>){
    busy(true);warn("")
    try{await fn();await refresh()}catch(e){warn(String(e))}finally{busy(false)}
  }
  if(!data||!cfg)return <p>{error||"正在载入项目…"}</p>
  const done=data.tasks.filter(t=>t.status==="done").length
  const save=(c:Config)=>act(async()=>{config(await api<Config>(url+"/config",c,"PUT"));list([])})
  const fields=({title,details,goal_id,status}:Card)=>({title,details,goal_id,status})
  const sessions=threads.filter(t=>t.project_id===project.id&&!t.archived)
  return <div className="work">
    <div className="row"><h2>{project.name}</h2><small>{readOnly?"已归档":done+" / "+data.tasks.length+" 已完成"}</small></div>
    <div className="row tabs">{["概览","任务","会话","文件","设置"].map(n=>
      <button key={n} aria-pressed={tab===n} onClick={()=>show(n)}>{n}</button>)}</div>
    {error&&<p role="alert">{error}</p>}
    {tab==="概览"&&<>
      <div className="progress"><div style={{width:100*done/Math.max(data.tasks.length,1)+"%"}}/></div>
      <h3>项目目标</h3>
      {data.goals.map(g=><div className="line" key={g.id}><span>{g.text}</span><small>{g.deadline?.slice(0,10)}</small>
        {data.sequences?.some(s=>s.goal===g.id)&&<button disabled={loading} onClick={()=>act(()=>api(url+"/goals/"+g.id+"/sequence",{},"DELETE"))}>停止后续任务</button>}
        {features.planning&&!readOnly&&<button disabled={loading} title="使用默认模型拆解，确认后加入看板" onClick={()=>act(async()=>{
          const r=await api<{steps:{title:string;details:string}[]}>(url+"/goals/"+g.id+"/plan",{})
          preview({goal:g.id,steps:r.steps})
        })}>拆解目标</button>}
        {!readOnly&&<button onClick={()=>act(()=>api("goals/"+g.id,{},"DELETE"))}>移除</button>}</div>)}
      {!readOnly&&<form className="line" onSubmit={e=>{e.preventDefault();const f=e.currentTarget,d=new FormData(f)
        act(async()=>{await api("goals",{project_id:project.id,text:d.get("goal"),deadline:d.get("date")?new Date(String(d.get("date"))).toISOString():null});f.reset()})}}>
        <input name="goal" required maxLength={2000} placeholder="给项目设定一个长期目标"/><input type="date" name="date" aria-label="目标期限"/>
        <button disabled={loading}><Plus/>添加目标</button></form>}
      {roadmap&&<section><b>建议计划 · {roadmap.steps.length} 项</b>
        {roadmap.steps.map((s,i)=><p key={i}>{i+1}. {s.title}　{s.details}</p>)}
        <div className="row"><button onClick={()=>preview(undefined)}>关闭计划</button>
        <button className="solid" disabled={loading||!roadmap.steps.length} onClick={()=>act(async()=>{
          await api(url+"/goals/"+roadmap.goal+"/adopt",{steps:roadmap.steps})
          preview(undefined);show("任务")
        })}>加入看板</button>
        <button disabled={loading||!roadmap.steps.length} onClick={()=>{
          if(confirm("按顺序启动以上任务，使用项目授权的工具、共享资料和模型。前序任务的交付文件会传给后续任务。每项最多并发 5 个子助理，会产生模型费用。继续？"))
            act(async()=>{
              await api(url+"/goals/"+roadmap.goal+"/adopt?execute=true",{steps:roadmap.steps})
              preview(undefined);show("任务")
            })
        }}>加入并依次执行</button></div></section>}
      <h3>下一步</h3>
      {data.tasks.filter(t=>!["done","cancelled"].includes(t.status)).slice(0,4).map(t=>
        <button className="line" key={t.id} onClick={()=>show("任务")}><span>{t.title}</span><small>{states[t.status]}</small></button>)}
      <div className="row"><button className="accent" onClick={()=>show("任务")}>打开任务看板 <ArrowUpRight/></button>
      {features.workflows&&<button onClick={()=>dialog("workflows")}>工作流</button>}
      <button onClick={()=>dialog("schedules")}>管理自动化 · {data.schedules.length}</button></div>
      {data.schedules.map(s=><small key={s.id}>{s.name} · {s.due?new Date(s.due).toLocaleString():"未启用"}　</small>)}
    </>}
    {tab==="任务"&&<>
      {features.planning&&<label><input type="checkbox" checked={planning} onChange={e=>plan(e.target.checked)}/>
        执行时启用规划与协作，最多并行 5 个子助理，可能增加模型费用</label>}
      {!readOnly&&<form className="cardform" key={card?.id||"new"} onSubmit={e=>{
        e.preventDefault();const f=e.currentTarget,d=Object.fromEntries(new FormData(f));act(async()=>{
          await api(url+"/tasks"+(card?"/"+card.id:""),{...d,status:card?.status||"todo",goal_id:d.goal_id||null},card?"PUT":"POST")
          editCard(undefined);f.reset()
        })}}>
        <input required name="title" maxLength={160} defaultValue={card?.title} placeholder="任务名称"/>
        <input name="details" maxLength={16000} defaultValue={card?.details} placeholder="补充要求与验收标准"/>
        <div className="row"><select name="goal_id" defaultValue={card?.goal_id||""}><option value="">不关联目标</option>
          {data.goals.map(g=><option key={g.id} value={g.id}>{g.text}</option>)}</select>
          {card&&<button type="button" onClick={()=>editCard(undefined)}>放弃</button>}
          <button disabled={loading} className="solid">{card?"保存任务":"添加任务"}</button></div>
      </form>}
      {Object.entries(states).map(([k,v])=>{
        const tasks=data.tasks.filter(t=>t.status===k)
        return tasks.length>0&&<div key={k}><h3>{v} · {tasks.length}</h3>
          {tasks.map(t=><section key={t.id}>
            <strong>{t.title}</strong><p>{t.details}</p><small>{data.goals.find(g=>g.id===t.goal_id)?.text}</small>
            <div className="row">
            {t.session_id&&<button onClick={()=>jump(t.session_id!)}>查看会话</button>}
            {!readOnly&&t.status!=="running"&&<>
              <select aria-label="任务状态" disabled={loading||!!card} value={t.status} onChange={e=>{const status=e.target.value
                act(()=>api(url+"/tasks/"+t.id,{...fields(t),status},"PUT"))}}>
                {Object.entries(states).filter(([s])=>s!=="running").map(([s,n])=><option key={s} value={s}>{n}</option>)}</select>
              <button onClick={()=>editCard(t)}>编辑</button>
              <button className="accent" disabled={loading||!!card} onClick={()=>act(async()=>{
                const result=await api<{session_id:string}>(url+"/tasks/"+t.id+"/start"+(planning?"?planning=true":""),{})
                jump(result.session_id)
              })}><Play/>{t.run_id?"再次执行":"执行"}</button></>}
            </div>
          </section>)}</div>
      })}
    </>}
    {tab==="会话"&&<>{sessions.map(s=><button className="line" key={s.id} onClick={()=>jump(s.id)}>{s.name}</button>)}
      <p>在下方发送消息，开启新的项目会话。</p></>}
    {tab==="文件"&&<>
      <h3>共享资料</h3>
      <p>项目内的会话与自动化会读取已保存的资料。目录文件每次运行重新复制到 project/，原件保持不变。</p>
      {data.inputs.map(f=><div className="line" key={f.id}><span>{f.name}</span><button disabled={readOnly||loading}
        onClick={()=>save({...data.config,file_ids:data.config.file_ids.filter(i=>i!==f.id)})}>移除</button></div>)}
      {features.workspace&&!readOnly&&<label>上传共享资料<input disabled={loading} type="file" multiple onChange={e=>{
        const files=Array.from(e.target.files||[])
        act(async()=>{const ids=await upload(files)
          config(await api<Config>(url+"/config",{...data.config,file_ids:[...data.config.file_ids,...ids]},"PUT"));list([])})
      }}/></label>}
      {data.local&&!readOnly&&<>
        <h3>本地目录</h3><small>{data.config.directory||"未绑定"} · 已选 {data.config.paths.length} 个文件</small>
        <div className="line"><input aria-label="本地目录" placeholder="输入绝对路径" value={cfg.directory}
          onChange={e=>{config({...cfg,directory:e.target.value,paths:[]});list([])}}/>
          {desktop&&<button onClick={()=>act(async()=>{const path=await call<string>("directory")
            if(path){config({...cfg,directory:path,paths:[]});list([])}})}><FolderOpen/>选择</button>}
          <button disabled={!cfg.directory||loading} onClick={()=>act(async()=>list(await api<string[]>(url+"/browse",{directory:cfg.directory})))}>浏览</button></div>
        {paths.length>0&&<><input placeholder="筛选路径" onChange={e=>search(e.target.value)}/>
          <div className="pathlist">{paths.filter(p=>p.includes(filter)).map(p=><label key={p}>
            <input type="checkbox" checked={cfg.paths.includes(p)} onChange={e=>config({...cfg,paths:e.target.checked?[...cfg.paths,p]:cfg.paths.filter(s=>s!==p)})}/>{p}</label>)}</div>
          <button disabled={loading||!cfg.paths.length} onClick={()=>save(cfg)}><CheckCircle2/>绑定选中的 {cfg.paths.length} 个文件</button></>}
        {data.config.directory&&<button disabled={loading} onClick={()=>save({...data.config,paths:[],directory:""})}>解除绑定</button>}
      </>}
      <h3>交付物</h3>
      {data.deliveries.map(f=><button key={f.path} className="line" onClick={()=>jump(f.session_id)}><span>{f.path.split("/").slice(2).join("/")}</span><small>{f.name}</small></button>)}
    </>}
    {tab==="设置"&&<>
      <h3>项目指令</h3><p>{project.instructions||"暂无项目指令"}</p>
      <div className="row"><button onClick={edit}>编辑项目信息</button>
        {features.extensions&&<button onClick={()=>dialog("projectExtensions")}>项目扩展</button>}</div>
      <h3>默认对话模型</h3>
      <SearchSelect label="项目默认对话模型" disabled={loading||readOnly} value={data.config.model}
        options={[{value:"",label:"跟随工作区"},...modelOptions(models)]}
        choose={model=>act(async()=>{
          const saved=await api<Config>(url+"/config",{...data.config,model},"PUT")
          config(saved);choose(saved.model||models[0])
        })}/>
      {features.memory&&<><h3>项目记忆</h3><Memories projects={[project]} project={project.id}/></>}
    </>}
  </div>
}
