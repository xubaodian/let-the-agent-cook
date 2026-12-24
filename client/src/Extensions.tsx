import {SkillVersions} from "./SkillVersions"
import {useEffect, useState, type FormEvent} from "react"
import {Check, Plug, Plus, Trash2} from "lucide-react"
import {api} from "./api"
import "./extensions.css"

export type Selection={skills:string[];plugins:string[];mcp_tools:string[]}
type Server={name:string;type:string;target:string;plugin:string|null;tools:string[];revision:string}
type Catalog={
  local:boolean;scope:string;selection:Selection;initial:Selection;skills:string[]
  packages:{kind:string;id:string;source:string;name:string}[]
  plugins:{name:string;description:string;skills:string[];provided:string[];agents:string[];hooks:number}[]
  servers:Server[]
}
const clean=(s:Selection):Selection=>({skills:s.skills,plugins:s.plugins,mcp_tools:s.mcp_tools})
const names:Record<keyof Selection,string>={skills:"Skills",plugins:"Plugins",mcp_tools:"MCP"}
const summary=(s:Selection)=>s.skills.length+" 个 Skill · "+s.plugins.length+" 个 Plugin · "+s.mcp_tools.length+" 个工具"
const scopeName=(v:string)=>v.startsWith("project/")?"项目":v.startsWith("session/")?"会话":"全局"

type Kind=keyof Selection
const required=(p:Catalog["plugins"][number],v:Selection)=>
  p.skills.filter(s=>!p.provided.includes(s)&&!v.skills.includes(s))
const missing=(data:Catalog,v:Selection)=>Array.from(new Set(data.plugins
  .filter(p=>v.plugins.includes(p.name)).flatMap(p=>required(p,v))))

function Choices({data,value,change,probe,start="skills",add,highlight,onTab,compact}:{
  data:Catalog;value:Selection;change:(v:Selection)=>void;probe?:(s:Server)=>void
  compact?:boolean;start?:Kind;add?:(method:string)=>void;highlight?:string;onTab?:(k:Kind)=>void
}){
  const [kind,tab]=useState<Kind>(start)
  const [query,search]=useState("")
  const [review,verify]=useState<Server>()
  function show(key:Kind,q=""){tab(key);onTab?.(key);search(q);verify(undefined)}
  function check(key:Kind,name:string,label=name){
    const enabled=value[key].includes(name)
    return <label><input type="checkbox" checked={enabled} onChange={()=>{
      const next={...clean(value),[key]:enabled?value[key].filter(x=>x!==name):[...value[key],name]}
      if(key==="plugins"&&enabled){
        const owned=data.servers.filter(s=>s.plugin===name)
        next.mcp_tools=next.mcp_tools.filter(t=>!owned.some(s=>t.startsWith(s.name+"/")))
      }
      change(next)
    }}/>{label}</label>
  }
  const matches=(v:string)=>v.toLowerCase().includes(query.toLowerCase().trim())
  const skills=data.skills.filter(matches)
  const plugins=data.plugins.filter(p=>matches([p.name,p.description,...p.skills].join(" ")))
  const servers=data.servers.filter(s=>matches(s.name)||matches(s.plugin||"")||s.tools.some(matches))
  const requests=missing(data,value)
  const available=requests.filter(r=>data.skills.includes(r))
  const fresh=(name:string)=>name===highlight?<small className="fresh">刚导入</small>:null
  return <>
    {(!compact||kind!=="skills")&&<div className="row ex-tabs">{(Object.keys(names) as Kind[]).map(k=>
      <button type="button" key={k} aria-pressed={kind===k} className={kind===k?"chosen":""} onClick={()=>show(k)}>
        {names[k]} · {value[k].length}</button>)}</div>}
    <div className="row ex-search">
      <input type="search" aria-label="搜索扩展" placeholder={kind==="mcp_tools"?"搜索服务或工具":"搜索 "+names[kind]}
        value={query} onChange={e=>search(e.target.value)} onKeyDown={e=>{if(e.key==="Enter")e.preventDefault()}}/>
      {add&&kind==="plugins"&&<button type="button" onClick={()=>add("folder")}><Plus/>导入 Plugin</button>}
      {add&&kind==="mcp_tools"&&<button type="button" onClick={()=>add("mcp")}><Plus/>添加 MCP</button>}
    </div>
    {!!requests.length&&<div className="ex-info">
      缺少依赖 · {requests.join("、")}
      {!!available.length&&<button type="button" className="accent" onClick={()=>change({...clean(value),skills:[...value.skills,...available]})}>
        补齐 {available.length} 个 Skill</button>}
      {available.length<requests.length&&<p>部分依赖不在列表中，请先安装或取消对应的插件。</p>}
    </div>}
    {kind==="skills"&&skills.map(name=><div key={name} className="row ex-item">{check("skills",name)}{fresh(name)}
      <small>{data.packages.some(x=>x.kind==="skills"&&x.name===name)?"已导入":data.local?"内置":"服务提供"}</small></div>)}
    {kind==="plugins"&&plugins.map(p=>{
      const owned=data.servers.filter(s=>s.plugin===p.name)
      return <section key={p.name} className="ex-card">
        <div className="row">{check("plugins",p.name)}{fresh(p.name)}</div>
        <p>{p.description}</p>
        <small>{p.hooks} 个 Hook · {p.agents.join(" · ")||"无子助理"}</small>
        {!!p.provided.length&&<p>随包加载 {p.provided.join(" · ")}</p>}
        {!!p.skills.length&&<p>依赖 {p.skills.join(" · ")}</p>}
        {!!owned.length&&<button type="button" className="accent" onClick={()=>show("mcp_tools",p.name)}>
          <Plug/>配置关联的 MCP · {owned.length}</button>}
      </section>
    })}
    {kind==="mcp_tools"&&<>
      <p>先测试连接，再按需勾选工具。保存后授权才会生效。</p>
      {servers.map(s=>{
        const selected=value.mcp_tools.filter(t=>t.startsWith(s.name+"/"))
        const blocked=s.plugin&&!value.plugins.includes(s.plugin)
        const visible=matches(s.name)||matches(s.plugin||"")?s.tools:s.tools.filter(matches)
        const unavailable=selected.filter(t=>!s.tools.includes(t.slice(s.name.length+1)))
        return <section key={s.name} className="ex-card">
          <div className="row"><strong>{s.name}</strong>{fresh(s.name)}<small>{s.type} · 已选 {selected.length} / {s.tools.length}</small></div>
          <p className="ex-target">{s.target}</p>
          {s.plugin&&<small>来自 {s.plugin}</small>}
          {blocked&&<button type="button" className="accent" onClick={()=>show("plugins",s.plugin!)}>前往启用 {s.plugin}</button>}
          {probe&&(review===s?<div className="ex-info">
            <strong>{s.type==="stdio"?"将在运行主机启动此命令":"将向此地址发起连接"}</strong>
            <p>{s.target}</p>
            <div className="row">
              <button type="button" onClick={()=>verify(undefined)}>取消</button>
              <button type="button" className="solid" onClick={()=>{verify(undefined);probe(s)}}>信任并连接</button>
            </div>
          </div>:<button type="button" onClick={()=>verify(s)}><Plug/>测试连接并发现工具</button>)}
          {!blocked&&(visible.length?visible.map(tool=><div key={tool} className="ex-item">{check("mcp_tools",s.name+"/"+tool,tool)}</div>):
            <p>{probe?"尚未发现工具，请检查服务后重试。":"请先在插件管理中发现工具。"}</p>)}
          {!!unavailable.length&&<div className="ex-info">未在当前列表中发现以下已选工具，请重新测试或取消授权。
            {unavailable.map(t=><div key={t}>{check("mcp_tools",t)}</div>)}</div>}
          {!!selected.length&&<button type="button" onClick={()=>change({...clean(value),mcp_tools:value.mcp_tools.filter(t=>!selected.includes(t))})}>
            清除此服务的授权</button>}
        </section>
      })}
    </>}
    {!(kind==="skills"?skills:kind==="plugins"?plugins:servers).length&&<p>{query?"没有匹配项，请修改搜索条件。":"此环境暂无可选的 "+names[kind]+"。"}</p>}
  </>
}

export function ScheduleExtensions({value,change}:{value?:Selection|null;change:(v:Selection)=>void}){
  const [data,load]=useState<Catalog>()
  const [error,warn]=useState("")
  useEffect(()=>{api<Catalog>("extensions").then(load).catch(e=>warn(String(e)))},[])
  return <details className="extensions"><summary>任务扩展 · {value?summary(value):"服务初始配置"}</summary>
    <p>独立于聊天配置。仅勾选允许无人值守运行的工具，之后新增的扩展不会自动加入。</p>
    {error&&<p role="alert">{error}</p>}
    {data&&<>
      <button type="button" onClick={()=>change({skills:[],plugins:[],mcp_tools:[]})}>清空扩展选择</button>
      <Choices data={data} value={value||data.initial} change={change}/>
    </>}
  </details>
}

function encoded(file:File){
  return new Promise<string>((resolve,reject)=>{
    const reader=new FileReader()
    reader.onload=()=>resolve(String(reader.result).split(",")[1])
    reader.onerror=()=>reject(Error("无法读取所选文件"))
    reader.readAsDataURL(file)
  })
}
function Install({install,initial,draft=false}:{initial:string;draft?:boolean;install:(load:()=>Promise<unknown>)=>void}){
  const [method,set]=useState(initial)
  const [args,params]=useState([""])
  const [transport,select]=useState("streamable-http")
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const fd=new FormData(e.currentTarget)
    const val=(k:string)=>String(fd.get(k)||"").trim()
    install(async()=>{
      if(method==="github")return {github:val("url")}
      if(method==="skill")return {markdown:val("text")+"\n"}
      if(method==="json"){
        let config
        try{config=JSON.parse(val("text"))}catch{throw Error("JSON 格式无效，请检查双引号、逗号和括号。")}
        if(!config?.mcpServers||typeof config.mcpServers!=="object"||Array.isArray(config.mcpServers)||!Object.keys(config.mcpServers).length)
          throw Error("请提供包含至少一个服务的 mcpServers 对象。")
        for(const entry of Object.values(config.mcpServers)){
          if(!entry||typeof entry!=="object"||Array.isArray(entry))throw Error("请检查服务名称下的连接配置。")
          // Accept common client snippets with an implicit transport. The service validates the final schema.
          const server=entry as Record<string,unknown>
          if(!server.type&&server.command&&!server.url)server.type="stdio"
          if((!server.type||server.type==="http")&&server.url&&!server.command)server.type="streamable-http"
        }
        return {mcpServers:config.mcpServers}
      }
      if(method==="mcp"){
        if(transport==="streamable-http"){
          const url=new URL(val("url"))
          const local=["localhost","127.0.0.1","[::1]"].includes(url.hostname)
          if(url.username||url.password||url.hash||url.search||(url.protocol!=="https:"&&!(local&&url.protocol==="http:")))
            throw Error("请使用 HTTPS 或本机 HTTP 地址，移除内嵌凭据、查询参数和片段。")
        }else if(!val("command"))throw Error("请填写启动命令。")
        const token=val("token")
        const config=transport==="stdio"?{type:transport,command:val("command"),args:args.filter(a=>a!=="")}:
          {type:transport,url:val("url"),...(token?{headers:{Authorization:"Bearer "+token}}:{})}
        return {mcpServers:{[val("name")]:config}}
      }
      const files=fd.getAll("files") as File[]
      if(!files[0]?.name||files.length>512||files.reduce((sum,f)=>sum+f.size,0)>16*1024**2)
        throw Error("请选择一个扩展包，最多 512 个文件，共 16 MiB。")
      if(method==="zip")return {zip:await encoded(files[0])}
      return {files:Object.fromEntries(await Promise.all(files.map(async f=>
        [f.webkitRelativePath.split("/").slice(1).join("/")||f.name,await encoded(f)])))}
    })
  }
  return <form onSubmit={submit}>
    <label>添加方式<select value={method} onChange={e=>set(e.target.value)}>
      <option value="folder">本机文件夹</option><option value="zip">ZIP 压缩包</option>
      <option value="github">公开 GitHub 仓库或目录</option><option value="skill">编写 Skill</option>
      {!draft&&<><option value="mcp">配置 MCP 服务</option><option value="json">导入 MCP JSON</option></>}
    </select></label>
    {method==="folder"&&<label>选择包含 SKILL.md 或 plugin.json 的文件夹
      <input key="folder" type="file" required name="files" multiple ref={e=>{e?.setAttribute("webkitdirectory","")}}/></label>}
    {method==="zip"&&<label>选择单个扩展包<input key="zip" type="file" required name="files" accept=".zip"/></label>}
    {method==="github"&&<label>GitHub URL<input type="url" name="url" required placeholder="https://github.com/owner/repo/tree/main/skill"/></label>}
    {method==="skill"&&<label>SKILL.md<textarea key="skill" required name="text"
      defaultValue={"---\nname: my-skill\ndescription: 整理会议纪要\n---\n列出结论、负责人和截止日期。"} /></label>}
    {method==="json"&&<label>mcpServers 配置<textarea key="json" required name="text" autoComplete="off"
      placeholder={'{"mcpServers":{"demo":{"type":"stdio","command":"node","args":["server.js"]}}}'}/></label>}
    {method==="mcp"&&<>
      <label>服务名称<input name="name" required maxLength={64} pattern="[a-zA-Z0-9_.\-]+" title="字母、数字、点、下划线或连字符" placeholder="project-data"/></label>
      <div className="row ex-tabs" role="group" aria-label="连接类型">
        {["streamable-http","stdio"].map(t=><button type="button" key={t} aria-pressed={transport===t}
          className={transport===t?"chosen":""} onClick={()=>select(t)}>{t==="stdio"?"本机命令 · stdio":"远程地址 · HTTP"}</button>)}
      </div>
      {transport==="stdio"?<>
        <label>启动命令<input name="command" required placeholder="例如 npx"/></label>
        <small>每个参数单独填写，含空格的路径也只占一项。</small>
        {args.map((arg,i)=><div key={i} className="row">
          <input aria-label={"参数 "+(i+1)} placeholder="命令参数" value={arg}
            onChange={e=>params(args.map((a,j)=>i===j?e.target.value:a))}/>
          <button type="button" aria-label={"移除参数 "+(i+1)} onClick={()=>params(args.filter((_,j)=>i!==j))}><Trash2/></button>
        </div>)}
        <button type="button" onClick={()=>params([...args,""])}><Plus/>添加参数</button>
      </>:<>
        <label>服务地址<input name="url" type="url" required placeholder="https://example.com/mcp"/></label>
        <small>使用 HTTPS 或本机地址。请勿在地址中包含凭据或查询参数。</small>
        <label>Bearer Token（可选）<input name="token" type="password" autoComplete="off"/></label>
      </>}
    </>}
    <small>仅导入可信包。命令可能在本机执行，密钥请放在 headers 或 env 中。导入后需另行勾选并保存。</small>
    <button className="solid">{draft?"保存草稿":"导入扩展"}</button>
  </form>
}

type Props={project:string;session:string;draft?:Selection;chat:boolean;setDraft:(v?:Selection)=>void
  hub?:"skills"|"manage";initialKind?:Kind;guided?:()=>void;projectScope?:boolean}
export function Extensions({project,session,draft,chat,setDraft,initialKind="skills",guided,projectScope,hub}:Props){
  const [scope,choose]=useState(chat?"session":projectScope?"project":"global")
  const [start,focus]=useState<Kind>(initialKind)
  const [highlight,mark]=useState("")
  const [data,load]=useState<Catalog>()
  const [value,change]=useState<Selection>()
  const [busy,lock]=useState(false)
  const [message,info]=useState("")
  const [error,warn]=useState("")
  const [adding,add]=useState("")
  const [version,updateVersion]=useState(false)
  const pending=scope==="session"&&!session
  const path="extensions?"+new URLSearchParams({
    project:scope==="global"?"":project,session:scope==="session"?session:""
  })
  const baseline=pending&&draft?draft:data?.selection
  const dirty=value&&baseline&&(Object.keys(names) as Kind[]).some(k=>value[k].length!==baseline[k].length||value[k].some(v=>!baseline[k].includes(v)))
  function install(method:string,draft=false){
    updateVersion(draft);add(method);info("");warn("")
  }
  function display(c:Catalog){load(c);change(clean(pending&&draft?draft:c.selection))}
  async function act(fn:()=>Promise<void>){
    lock(true);info("");warn("")
    try{await fn()}catch(e){warn((e as Error).message)}finally{lock(false)}
  }
  async function refresh(){display(await api<Catalog>(path))}
  useEffect(()=>{load(undefined);act(refresh)},[scope])
  function save(reset:boolean){
    if(!value)return
    act(async()=>{
      if(pending){
        setDraft(reset?undefined:clean(value))
        if(reset&&data)change(clean(data.selection))
      }else display(await api<Catalog>(path,reset?null:clean(value),"PUT"))
      if(!reset)guided?.()
      info(reset?"已恢复继承设置":"已保存，下一次任务生效。")
    })
  }
  function probe(s:Server){
    act(async()=>{
      const {tools}=await api<{tools:string[]}>("extensions/test",{name:s.name,revision:s.revision,confirmed:true})
      load(d=>d&&({...d,servers:d.servers.map(server=>server.name===s.name?{...server,tools}:server)}))
      info("已连接 "+s.name+"，发现 "+tools.length+" 个可选工具。")
    })
  }
  return <div className="panel extensions">
    <fieldset disabled={busy}>
      <div className="row ex-scope"><label>配置范围<select value={scope} disabled={!!adding} onChange={e=>{
        if(!dirty||confirm("放弃尚未保存的选择并切换范围？"))choose(e.target.value)
      }}>
        <option value="global">全局</option>{project&&<option value="project">当前项目</option>}
        <option value="session">{session?"当前会话":"下一个新会话"}</option>
      </select></label>
      {data?.local&&<button className="accent" onClick={()=>install(adding?"":"folder")}>{adding?"返回列表":"添加扩展"}</button>}</div>
      {error&&<p role="alert">{error}</p>}{message&&<p role="status"><Check/>{message}</p>}
      {busy&&<p>正在处理…</p>}
      {data&&value&&(adding?<Install initial={adding} draft={version} install={read=>act(async()=>{
        await api("extensions/install"+(version?"?draft=true":""),await read())
        const next=await api<Catalog>(path)
        const item=next.packages.find(p=>!data.packages.some(old=>old.id===p.id))
        focus(item?.kind==="mcp"?"mcp_tools":item?.kind==="plugins"?"plugins":"skills")
        mark(item?.name||"");load(next);add("")
        info(version?"草稿已保存，请比较版本并审批。":item?.kind==="mcp"?"已导入。请测试连接并选择需要的工具。":"已导入。请在列表选择并保存。")
      })}/>:<>
        {hub==="skills"?<p>按任务选择技能。全局选择适用于没有单独设置的项目和会话。</p>:
          <p>{data.local?"本机":"服务端"} · {pending&&draft?"新会话":scopeName(data.scope)}设置 · {summary(value)}</p>}
        {!data.local&&<small>由部署者安装扩展，此处仅能选择已开放的能力。</small>}
        <Choices compact={hub==="skills"} data={data} value={value} start={start} onTab={focus} highlight={highlight} add={data.local?install:undefined}
          change={v=>{change(v);info("")}} probe={probe}/>
        {data.local&&!chat&&start==="skills"&&<>
          <button onClick={()=>install("skill",true)}>提交 Skill 新版本或草稿</button>
          <SkillVersions reload={refresh}/>
        </>}
        {data.packages.length>0&&<details><summary>管理已导入的扩展</summary>
          {data.packages.map(item=><div className="row ex-item" key={item.id}>
            <span>{item.name}<small>{item.source}</small></span>
            <button title={"移除 "+item.name} onClick={()=>{
              if(confirm("移除整个扩展包及其授权？相关计划需要重新配置。"))act(async()=>{
                await api("extensions/"+item.id,{},"DELETE");await refresh();info("已移除扩展。")
              })
            }}><Trash2/>移除</button></div>)}</details>}
        <div className="row ex-actions"><button onClick={()=>save(true)}>{scope==="global"?"恢复默认":"恢复继承"}</button>
          <button onClick={()=>{info("");change(hub==="skills"?{...value,skills:[]}:{skills:[],plugins:[],mcp_tools:[]})}}>清空</button>
          {dirty&&<small>尚未保存</small>}
          <button className="solid" disabled={!!missing(data,value).length||!!(guided&&!value[initialKind].length)}
            onClick={()=>save(false)}>保存选择</button></div>
      </>)}
    </fieldset>
  </div>
}
