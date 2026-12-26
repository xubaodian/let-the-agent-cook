import "./style.css"
import {useEffect, useRef, useState, type ReactNode} from "react"
import {Personal} from "./Personal"
import {PluginHub} from "./PluginHub"
import {Automations, Inbox, useInbox} from "./Automations"
import {Inbox as InboxIcon, CalendarClock, Link2} from "lucide-react"
import {Extensions,type Selection} from "./Extensions"
import {BookOpen,Compass,Image as ImageIcon,MessageSquare,Puzzle,Search,UsersRound} from "lucide-react"
import {Guide} from "./Guide"
import {Memories} from "./Memories"
import {createRoot} from "react-dom/client"
import {ArrowUp, AtSign, Boxes, ChevronRight, Folder, FolderPlus, LogOut, Menu,
  MoreHorizontal, Paperclip, Pause, Play, Settings2, Square, SquarePen, X, Sparkles} from "lucide-react"
import {active, api, request, upload, versions, type Asset, type Features, type Models, type Project, type Run, type Thread} from "./api"
import {Preview} from "./Preview"
import {Turn,type ProgressSnapshot} from "./Turn"
import {Usage} from "./Usage"
import {ChartNoAxesColumn} from "lucide-react"
import {SearchSelect,modelOptions} from "./Select"
import {AssistantLocation,RemoteSettings} from "./Remote"
import {remoteDesktop} from "./api"
import {Desktop,desktop,call} from "./Setup"
import {TurnEffort,effortOptions,type Reasoning} from "./Reasoning"

import {Workflow} from "lucide-react"
import {Workflows} from "./Workflows"
import {Workspace} from "./Workspace"

function Brand(){return <div className="brand"><span><Boxes/></span>Agent Cook</div>}
function Dialog({title,close,children}:{title:string;close:()=>void;children:ReactNode}){
  return <dialog aria-label={title} ref={el=>{if(el&&!el.open)el.showModal()}} onCancel={close}>
    <header><b>{title}</b><button title="关闭" onClick={close}><X/></button></header>{children}</dialog>
}
function emptySession(){return {runs:[] as Run[],progress:new Map<string,ProgressSnapshot>()}}
function App({settings,guide,reasoning}:{settings?:(view?:"models"|"runtime"|"search")=>void;guide?:boolean;reasoning?:Reasoning}){
  const [models,setModels]=useState<Models>()
  const [modal,show]=useState(remoteDesktop?"personal":guide?"guide":"")
  const inbox=useInbox(!!models,()=>show(current=>current||"inbox"))
  const unread=inbox.items.filter(i=>!i.seen).length
  const inboxTitle=["收件箱",unread?unread+" 条未读":"",inbox.issue].filter(Boolean).join(" · ")
  const [features,configure]=useState<Features>()
  const [connecting,dial]=useState(false)
  const [model,setModel]=useState("")
  const [override,setOverride]=useState<string>()
  function choose(id:string){setModel(id);setOverride(undefined)}
  const effort=reasoning&&effortOptions(model,reasoning.supported,override??reasoning.defaults[model])
  const [image,pickImage]=useState("")
  const allowImages=reasoning?.provider!=="chatgpt"
  const canDisableImage=!!features?.image_opt_out||!models?.image.default
  const [projects,listProjects]=useState<Project[]>([])
  const [threads,listThreads]=useState<Thread[]>([])
  const [project,group]=useState("")
  const [session,select]=useState("")
  const [recent]=useState(()=>new Map<string,ReturnType<typeof emptySession>>())
  const [{runs,progress},load]=useState(emptySession)
  const pending=useRef<AbortController|null>(null)
  const [historyState,setHistoryState]=useState<"loading"|"ready"|"failed">("ready")
  const [newTurn,reviewTurn]=useState("")
  const [status,signal]=useState("")
  const [draft,type]=useState("")
  const [extensionDraft,setExtensionDraft]=useState<Selection>()
  const [files,attach]=useState<File[]>([])
  const [preview,open]=useState<Asset|null>(null)
  const [error,warn]=useState("")
  const [planning,plan]=useState(false)
  const [sending,lock]=useState(false)
  const [query,search]=useState("")
  const [side,toggle]=useState(innerWidth>760)
  const [edit,change]=useState<Project|Thread>()
  const [archive,archived]=useState(false)
  const field=useRef<HTMLTextAreaElement>(null)
  const feed=useRef<HTMLDivElement>(null)
  const pinned=useRef(true)
  const current=useRef("")
  const selected=threads.find(s=>s.id===session)
  const keyword=query.trim().toLowerCase()
  const matches=(name:string)=>!keyword||name.toLowerCase().includes(keyword)
  const visibleProjects=projects.filter(p=>(archive||!p.archived)&&(matches(p.name)||threads.some(t=>t.project_id===p.id&&(archive||!t.archived)&&matches(t.name))))
  const folder=projects.find(p=>p.id===project)
  const assets=versions(runs)
  const running=runs.find(active)
  const interrupted=runs.at(-1)?.recovery
  const queued=running?.status==="queued"&&!status
  const unavailable=!!session&&!runs.length&&historyState!=="ready"
  const paused=["run.paused","run.pausing"].includes(status)
  const report=(e:unknown)=>warn(e instanceof Error?e.message:String(e))

  async function connect(){
    if(connecting)return
    dial(true);warn("")
    try{
      const [m,f]=await Promise.all([api<Models>("models"),api<Features>("capabilities")])
      setModels(m);choose(m.chat.default||m.chat.available[0]||"");pickImage(m.image.default||"");configure(f)
      warn("");await index()
    }catch(e){report(e)}finally{dial(false)}
  }
  async function index(){
    const [p,s]=await Promise.all([api<Project[]>("projects"),api<Thread[]>("sessions")])
    listProjects(p);listThreads(s)
    return s
  }
  async function reload(key:string){
    if(!key||current.current!==key)return
    pending.current?.abort()
    const read=pending.current=new AbortController()
    const signal=AbortSignal.any([read.signal,AbortSignal.timeout(15000)])
    try{
      const response=await request("sessions/"+key,{signal})
      const rows:Run[]=await response.json()
      if(read.signal.aborted||current.current!==key)return
      const view={runs:rows,progress:recent.get(key)?.progress??new Map<string,ProgressSnapshot>()}
      recent.delete(key)
      recent.set(key,view)
      // Keep display state only inside this workbench, never across accounts or restarts.
      if(recent.size>6)recent.delete(recent.keys().next().value!)
      load(view)
      setHistoryState("ready")
    }catch{
      if(!read.signal.aborted&&current.current===key)setHistoryState("failed")
    }
  }
  useEffect(()=>()=>pending.current?.abort(),[])
  async function jump(id:string){
    const list=await index()
    visit(id,list.find(s=>s.id===id)?.project_id||"")
  }
  function visit(key="",parent=""){
    pending.current?.abort()
    if(key&&current.current===key){
      if(innerWidth<=760)toggle(false)
      show("")
      void reload(key)
      return
    }
    current.current=key
    setOverride(undefined)
    reviewTurn("")
    setExtensionDraft(undefined)
    if(models&&(!key||parent!==project)){
      choose(models.chat.default||models.chat.available[0]||"")
      pickImage(models.image.default||"")
    }
    const view=recent.get(key)??emptySession()
    plan(false);group(parent);select(key);load(view);signal("");type("");attach([]);open(null);show("");warn("")
    setHistoryState(key?"loading":"ready")
    if(innerWidth<=760)toggle(false)
    pinned.current=true
    if(key)void reload(key)
    field.current?.focus()
  }
  useEffect(()=>{if(desktop||remoteDesktop||sessionStorage.getItem("cook.token"))connect()},[])
  useEffect(()=>{
    if(!desktop||!models)return
    const refresh=()=>{index().then(()=>{if(current.current)return reload(current.current)}).catch(report)}
    window.addEventListener("focus",refresh)
    return ()=>window.removeEventListener("focus",refresh)
  },[models,desktop])
  useEffect(()=>{
    const node=feed.current
    if(!node)return
    const observer=new ResizeObserver(()=>{if(pinned.current&&(!project||!!session))node.scrollTop=node.scrollHeight})
    observer.observe(node.firstElementChild!)
    return ()=>observer.disconnect()
  },[models,session,project])
  function add(incoming:File[]){
    const next=[...files,...incoming]
    const names=next.map(f=>f.webkitRelativePath||f.name)
    if(new Set(names).size!==next.length)return warn("存在同名文件，请先移除旧附件。")
    const bundles=next.filter(f=>/\.publish\.zip$/i.test(f.name))
    const other=next.filter(f=>!bundles.includes(f))
    const limit=(f:File)=>/\.(glb|gltf|bin|ktx2|hdr|exr|basis|wasm|webp|jpe?g|png|avif|mp4|webm|ogg|mp3|wav)$/i.test(f.name)?25:16
    if(bundles.reduce((n,f)=>n+f.size,0)>128*1024**2)return warn("网页作品包合计不能超过 128 MiB。")
    if(next.length>256||other.some(f=>f.size>limit(f)*1024**2)||other.reduce((n,f)=>n+f.size,0)>32*1024**2)
      return warn("每次最多 256 个文件。普通附件每个最多 16 MiB，场景资源每个最多 25 MiB，合计最多 32 MiB。")
    warn("");attach(next)
  }
  async function send(){
    const message=draft.trim()
    if(!message||sending||unavailable||queued)return
    // Ordinary messages already restore the latest journal. Older versions may
    // have an intervening empty turn, so select their fallback only on request.
    const resume=message==="继续"?runs.findLast(r=>r.recovery):undefined
    warn("");lock(true);pinned.current=true
    try{
      if(running){
        if(files.length)throw Error("当前任务只接受文字补充。")
        await api("runs/"+running.run_id+"/steer",{text:message})
      }else{
        const file_ids=await upload(files)
        let key=session
        if(!key){
          const created=await api<{id:string}>("sessions",{name:Array.from(message).slice(0,38).join(""),project_id:project||null})
          key=created.id;current.current=key;select(key)
          setHistoryState("loading")
        }
        if(extensionDraft){
          await api("extensions?session="+encodeURIComponent(key),extensionDraft,"PUT")
          setExtensionDraft(undefined)
        }
        const turn={...(planning||resume?.planning?{planning:true}:{}),session_id:key,task:message,file_ids,model,
          ...(resume?.recovery?{resume_from:resume.recovery.source}:{}),...(allowImages?{image_model:image||null}:{}),
          ...(allowImages&&!image&&models?.image.default&&canDisableImage?{disable_image:true}:{}),
          ...(effort?{reasoning_effort:effort.value}:{})}
        const id=crypto.randomUUID()
        const started=await api<Run>("runs",turn,"POST",id).catch(e=>{
          if(e instanceof TypeError)return api<Run>("runs",turn,"POST",id)
          throw e
        })
        if(current.current===key){
          reviewTurn(started?.run_id||"")
          pickImage(models?.image.default||"")
        }
        signal("");await Promise.all([index(),reload(key)])
      }
      type("");attach([])
    }catch(e){
      report(e)
      if(!session&&current.current)void reload(current.current)
    }finally{lock(false)}
  }
  async function action(op:string){
    if(!running)return
    try{await api("runs/"+running.run_id+"/"+op,{});await reload(session)}catch(e){report(e)}
  }
  function editor(kind:string,item?:Project|Thread){change(item);show(kind)}
  async function save(data:FormData,kind=modal,item?:Project|Thread){
    try{
      const patch={name:data.get("name"),...(kind==="projects"?{instructions:data.get("instructions")}:{})}
      const result=await api<{id:string}>(kind+(item?"/"+item.id:""),patch,item?"PATCH":"POST")
      await index()
      if(!item){search("");visit("",result.id)}
      show("")
    }catch(e){report(e)}
  }
  async function archiveItem(){
    if(!edit)return
    try{await api(modal+"/"+edit.id,{archived:!edit.archived},"PATCH");await index();visit()}catch(e){report(e)}
  }
  function children(id:string){
    return threads.filter(t=>(t.project_id||"")===id&&(archive||!t.archived)&&matches(t.name)).map(t=>
      <div className={"navitem "+(t.id===session?"chosen":"")} key={t.id}>
        <button title={t.directory} disabled={sending} onClick={()=>visit(t.id,id)}>{t.directory?"CLI · ":""}{t.archived?"已归档 · ":""}{t.name}</button>
        <button aria-label={"管理 "+t.name} onClick={()=>editor("sessions",t)}><MoreHorizontal/></button>
      </div>)
  }
  const pickers=(compact:boolean)=>models&&<div className={compact?"quick-models":"model-fields"}>
    <div className="select-field">{!compact&&"对话模型"}
      <SearchSelect label="对话模型" value={model} choose={choose} disabled={!!running||sending}
        action={compact&&allowImages&&models.image.available.length?{label:"本次任务设置",open:()=>show("settings")}:undefined}
        options={models.chat.available.map(value=>({value,label:reasoning?.labels?.[value]||value}))} icon={<MessageSquare/>}/></div>
    {effort&&<div className="select-field turn-effort">{!compact&&"推理档位"}
      <TurnEffort model={reasoning?.labels?.[model]||model} selection={effort} choose={setOverride} disabled={!!running||sending}/>
      {!compact&&<small>{effort.hint}</small>}</div>}
    {!compact&&allowImages&&!!models.image.available.length&&<div className="select-field">图像模型
      <SearchSelect label="图像模型" value={image} choose={pickImage} disabled={!!running||sending} icon={<ImageIcon/>}
        options={[...(canDisableImage?[{value:"",label:"不使用图像模型"}]:[]),...modelOptions(models.image.available)]}/></div>}
  </div>
  const notice=error&&<div role="alert">{error}<button type="button" aria-label="关闭提示" onClick={()=>warn("")}><X/></button></div>
  if(!models&&remoteDesktop)return <div className="welcome">{error?<div>{notice}<button onClick={connect}>重试连接</button></div>:"正在连接远程助理…"}</div>
  if(!models&&settings)return <div className="welcome">{error?<div>{notice}<button onClick={()=>settings()}>检查本地设置</button></div>:"正在打开工作台…"}</div>
  if(!models)return <div className="welcome"><form onSubmit={e=>{
    e.preventDefault()
    const token=String(new FormData(e.currentTarget).get("token")).trim()
    if(!token)return warn("请输入服务令牌。")
    if(!connecting){sessionStorage.setItem("cook.token",token);connect()}
  }}>
    <Brand/><h1>连接你的工作区</h1><p>使用 Agent Cook 服务令牌连接 {location.host}。<br/>模型密钥由服务端保管。</p>
    <input name="token" disabled={connecting} autoComplete="off" type="password" placeholder="服务令牌 · server.token" aria-label="服务令牌" required/>
    <button className="solid" disabled={connecting}>{connecting?"正在连接…":"连接工作区"} <ChevronRight/></button>{notice}
  </form></div>
  return <div className={"shell"+(side?" sidebar":"")+(preview?" opened":"")}>
    {side&&<nav>
      <div className="nav-top">
        <Brand/>
        <div className="nav-actions" role="group" aria-label="快捷入口">
          <button aria-label="收件箱" title={inboxTitle} aria-description={inboxTitle}
            onClick={()=>{inbox.refresh();show("inbox")}}><InboxIcon/>
            {unread>0&&<em aria-hidden="true">{unread>9?"9+":unread}</em>}
          </button>
          {features?.memory&&<button aria-label="记忆中心" title="记忆中心" onClick={()=>show("memory")}><BookOpen/></button>}
          <button aria-label="新手引导" title="新手引导" onClick={()=>{warn("");change(undefined);show("guide")}}><Compass/></button>
        </div>
      </div>
      {remoteDesktop&&<div className="server-label">远程工作台</div>}
      <button className="new" onClick={()=>visit()} disabled={sending}><SquarePen/>新会话</button>
      <button onClick={()=>show("schedules")}><CalendarClock/>定时任务</button>
      <button onClick={()=>show("plugins")}><Puzzle/>插件</button>
      <button onClick={()=>show("personal")}><Sparkles/>个人助理</button>
      {features?.workflows&&<button onClick={()=>show("workflows")}><Workflow/>工作流</button>}
      <div className="nav-search"><Search/><input type="search" aria-label="查找项目和会话" placeholder="查找项目和会话" value={query} onChange={e=>search(e.target.value)}/></div>
      <div className="label">项目<button className="show-archives" aria-pressed={archive} title="显示归档内容" onClick={()=>archived(!archive)}>归档</button><button title="新建项目" onClick={()=>editor("projects")}><FolderPlus/></button></div>
      <div className="navigation">
        {visibleProjects.map(p=><div key={p.id} className="tree">
          <div className="row"><button className="project" disabled={sending} onClick={()=>visit("",p.id)}><Folder/>{p.archived?"已归档 · ":""}{p.name}</button>
          <button aria-label={"管理 "+p.name} onClick={()=>editor("projects",p)}><MoreHorizontal/></button></div>
          {children(p.id)}
        </div>)}
        {!projects.length&&<button className="hint" onClick={()=>editor("projects")}>按项目整理会话</button>}
        <div className="label">独立会话</div>{children("")}
        {query.trim()&&!visibleProjects.length&&!children("").length&&<button className="hint" onClick={()=>search("")}>没有匹配项，清除搜索</button>}
      </div>
      <div className="nav-bottom"><button onClick={()=>settings?settings():show("settings")}><Settings2/>模型设置</button></div>
    </nav>}
    <main>
      <header><button title="切换侧栏" onClick={()=>toggle(!side)}><Menu/></button>
        {remoteDesktop&&<small>远程 / </small>}
        {folder&&<button title="项目首页" onClick={()=>visit("",folder.id)}>{folder.name} /</button>}<b>{selected?.name||"新会话"}</b>
        {features?.workflows&&selected&&!selected.archived&&!running&&runs.length>0&&
          <button className="make-flow" aria-label="生成工作流" title="从对话生成工作流" onClick={()=>show("extract")}><Workflow/><span>生成工作流</span></button>}
        {desktop&&selected?.revision&&<button title={"agent-cook resume "+session} onClick={()=>
          navigator.clipboard.writeText("agent-cook resume "+session).then(()=>warn("已复制终端续接命令")).catch(report)
        }>复制续接命令</button>}
        <button className="usage-link" aria-label="查看用量" title="查看用量" onClick={()=>show("usage")}><ChartNoAxesColumn/><span>用量</span></button>
        {assets.length>0&&<button onClick={()=>open(preview?null:assets.at(-1)!)}><Folder/>产物 {assets.length}</button>}
      </header>
      {!modal&&notice}
      <div className="feed" ref={feed} onScroll={e=>{
        const el=e.currentTarget;pinned.current=el.scrollHeight-el.clientHeight-el.scrollTop<90
      }}>
        <div className="column">
          {folder&&!session&&features?.projects?<Workspace key={project} project={folder} threads={threads} features={features}
            choose={choose} models={models.chat.available} jump={jump} dialog={show} edit={()=>editor("projects",folder)}/>:
          runs.length===0&&!session&&<div className="intro">
            <div className="mark"><Sparkles/></div>
            <h1>{folder?"在「"+folder.name+"」里开始":"今天，想完成什么？"}</h1>
            <p>给我一个目标，或带上你的资料。</p>
            <button className="intro-guide" onClick={()=>{warn("");change(undefined);show("guide")}}><Compass/>打开新手引导<ChevronRight/></button>
          </div>}
          {session&&historyState==="failed"&&<div role="alert">{runs.length?"无法刷新会话，已保留上次进度。":"会话加载失败。"}
            <button onClick={()=>{setHistoryState("loading");void reload(session)}}>重新加载</button>
          </div>}
          {session&&!runs.length&&historyState!=="failed"&&<p className="hint" role="status">
            {historyState==="loading"?"正在加载会话…":"这个会话还没有消息。"}
          </p>}
          {runs.map(r=><Turn key={r.run_id} run={r} progress={progress} autoReview={!!newTurn&&r.run_id===newTurn} assets={assets.filter(a=>a.run===r.run_id)}
          open={open} signalState={s=>{if(current.current===session)signal(s)}} finish={()=>void reload(session)}/>)}
        </div>
      </div>
      <div className="composer column">
        {running&&<div className="row"><i/>{queued?"等待空闲名额":paused?(status==="run.paused"?"已暂停":"将在当前操作完成后暂停"):"任务进行中"}
          {!queued&&<button onClick={()=>action(paused?"resume":"pause")}>{paused?<Play/>:<Pause/>}{paused?"继续":"暂停"}</button>}
          <button onClick={()=>action("cancel")}><Square/>停止</button></div>}
        <div className="input" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();if(features?.workspace&&!running)add(Array.from(e.dataTransfer.files))}}>
          <div className="chips">{files.map((f,i)=><button key={i} onClick={()=>attach(files.filter(x=>x!==f))}>{f.name}<X/></button>)}</div>
          <textarea ref={field} placeholder={queued?"任务排队中，开始后可补充要求…":running?"补充要求，在下轮生效…":interrupted?"输入「继续」或补充新的要求…":"描述任务，输入 @ 引用产物…"} value={draft}
            onChange={e=>type(e.target.value)} onKeyDown={e=>{
              if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send()}
            }}/>
          {draft.endsWith("@")&&assets.length>0&&<div className="mentions">{assets.slice(-8).map(a=>
            <button key={a.id} onClick={()=>{open(a);type(draft.slice(0,-1))}}><AtSign/>{a.name} · v{a.version}</button>)}</div>}
          <div className="row controls">
            {features?.workspace&&!running&&[false,true].map(dir=><label key={String(dir)} title={dir?"添加文件夹":"添加文件"}>
              {dir?<Folder/>:<Paperclip/>}
              <input type="file" multiple hidden ref={el=>{if(dir)el?.setAttribute("webkitdirectory","")}}
                onChange={e=>{add(Array.from(e.target.files||[]));e.target.value=""}}/></label>)}
            {features?.planning&&!running&&<button className="plan-toggle" aria-label="协作" aria-pressed={planning} title="启用规划，最多 5 个子助理并行，可能增加模型费用" onClick={()=>plan(!planning)}><UsersRound/><span>协作</span></button>}
            {pickers(true)}
            <button className="send" aria-label="发送" disabled={!draft.trim()||sending||unavailable||queued} onClick={()=>send()}><ArrowUp/></button>
          </div>
        </div>
        <small>{features?.sandbox||"对话"} · {location.host}　 Shift + Enter 换行</small>
      </div>
    </main>
    {preview&&<Preview key={preview.run+preview.id} file={preview} files={assets} change={open} attach={(a,f,page)=>{
      add([f]);type(t=>t+" @"+a.name+"（v"+a.version+(page?" 第 "+page+" 页":"")+"） ")
      if(innerWidth<980)open(null)
      field.current?.focus()
    }}/>}
    {modal==="memory"&&<Dialog title="记忆中心" close={()=>show("")}><div className="panel memory-center">
      <Memories projects={projects} browse/></div></Dialog>}
    {modal==="guide"&&features&&<Dialog title="新手引导" close={()=>show("")}>
      {notice}<Guide models={models} features={features} projects={projects} project={project} session={session}
        visit={jump} draft={extensionDraft} setDraft={setExtensionDraft} close={()=>show("")} running={!!running||sending}
        create={data=>save(data,"projects")} compose={task=>{
          type(draft.trim()?draft+"\n"+task:task);show("");if(innerWidth<=760)toggle(false)
          requestAnimationFrame(()=>field.current?.focus())
        }}/>
    </Dialog>}
    {modal==="remote"&&<Dialog title="远程助理" close={()=>show("")}><RemoteSettings/></Dialog>}
    {(modal==="personal"||modal==="preferences")&&<Dialog title={remoteDesktop?"远程个人助理":"个人助理"} close={()=>show("")}>
      {desktop&&<AssistantLocation configure={()=>show("remote")}/>}
      {remoteDesktop&&<p>当前使用远程服务器。关闭此窗口即可返回本机，服务器会继续运行。</p>}
      <Personal projects={projects} visit={jump} connect={()=>show("plugins")} initialMemory={modal==="preferences"}/></Dialog>}
    {modal==="inbox"&&<Dialog title="收件箱" close={()=>show("")}><Inbox data={inbox} visit={jump} follow={()=>show("personal")}/></Dialog>}
    {modal==="projectExtensions"&&<Dialog title="会话与项目能力" close={()=>show("")}>
      <Extensions project={project} session={session} draft={extensionDraft} setDraft={setExtensionDraft} chat={false} projectScope/></Dialog>}
    {features?.workflows&&["workflows","extract"].includes(modal)&&<Dialog title="工作流" close={()=>show("")}>
      <Workflows source={modal==="extract"?selected:undefined} project={project} projects={projects} features={features} models={models} visit={jump}/>
    </Dialog>}
    {modal==="schedules"&&<Dialog title="定时任务" close={()=>show("")}><Automations extensions={features?.extensions} projects={projects} project={project} visit={jump}/></Dialog>}
    {modal==="plugins"&&<Dialog title="插件" close={()=>show("")}>
      <PluginHub preferences={()=>show("preferences")}
        useExample={task=>{type(draft.trim()?draft+"\n"+task:task);show("");if(innerWidth<=760)toggle(false);requestAnimationFrame(()=>field.current?.focus())}}
        extensions={features?.extensions?{project,session,draft:extensionDraft,setDraft:setExtensionDraft}:undefined}
        utilities={<>
          {settings&&<><button onClick={()=>{show("");settings("search")}}><Search/>Exa 网页搜索<ChevronRight/></button>
            <button onClick={()=>{show("");settings("runtime")}}><Settings2/>本地运行环境<ChevronRight/></button></>}
          {desktop&&<button onClick={()=>show("remote")}><Link2/>远程助理<ChevronRight/></button>}
          {!settings&&!remoteDesktop&&<button onClick={()=>{sessionStorage.removeItem("cook.token");location.reload()}}><LogOut/>断开工作区</button>}
        </>}/>
    </Dialog>}
    {modal==="usage"&&<Dialog title="模型用量" close={()=>show("")}>
      <Usage session={session} managePlan={reasoning?.provider==="chatgpt"?()=>call("manageUsage").catch(report):undefined}/>
      {notice}
    </Dialog>}
    {modal==="settings"&&<Dialog title={settings?"本次任务设置":"模型设置"} close={()=>show("")}>
      {pickers(false)}
      <p>{settings?"选择只在当前工作台生效，默认设置保持不变。":"可用模型由服务端提供。"}</p>
      {allowImages&&!!models.image.available.length&&<small>发送后图像模型恢复默认。{reasoning?.provider==="openai"?"图片由 OpenAI API 单独计费。":reasoning?.provider==="openrouter"?"图片由 OpenRouter 计费。":""}</small>}
      {notice}
    </Dialog>}
    {["projects","sessions"].includes(modal)&&<Dialog title={edit?"编辑"+(modal==="projects"?"项目":"会话"):"新建项目"} close={()=>show("")}>
      <form onSubmit={e=>{e.preventDefault();save(new FormData(e.currentTarget),modal,edit)}}>
        <label>名称<input name="name" defaultValue={edit?.name} maxLength={160} required autoFocus/></label>
        {modal==="projects"&&<label>项目指令<textarea name="instructions" maxLength={12000} defaultValue={(edit as Project)?.instructions} placeholder="例如，所有分析都附上数据来源"/></label>}
        {notice}<div className="row">{edit&&<button type="button" onClick={archiveItem}>{edit.archived?"恢复":"归档"}</button>}
          <button className="solid">保存</button></div>
      </form>
    </Dialog>}
  </div>
}
createRoot(document.getElementById("root")!).render(desktop?<Desktop>{(settings,guide,reasoning)=><App settings={settings} guide={guide} reasoning={reasoning}/>}</Desktop>:<App/>)
