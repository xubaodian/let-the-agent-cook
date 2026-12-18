import {SkillVersions} from "./SkillVersions"
import {useEffect, useState, type FormEvent} from "react"
import {Check, Plug, Trash2} from "lucide-react"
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

function Choices({data,value,change,probe}:{data:Catalog;value:Selection;change:(v:Selection)=>void;probe?:(s:Server)=>void}){
  const [kind,tab]=useState<keyof Selection>("skills")
  function check(key:keyof Selection,name:string,label=name){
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
  return <>
    <div className="row ex-tabs">{(Object.keys(names) as (keyof Selection)[]).map(k=>
      <button type="button" key={k} className={kind===k?"chosen":""} onClick={()=>tab(k)}>{names[k]} · {value[k].length}</button>)}</div>
    {kind==="skills"&&data.skills.map(name=><div key={name} className="row ex-item">{check("skills",name)}
      <small>{data.packages.some(x=>x.kind==="skills"&&x.name===name)?"已导入":data.local?"内置":"服务提供"}</small></div>)}
    {kind==="plugins"&&data.plugins.map(p=><section key={p.name}>
      {check("plugins",p.name)}<p>{p.description}</p>
      <small>{p.hooks} 个 Hook · {p.agents.join(" · ")||"无子助理"}</small>
      {!!p.provided.length&&<p>随包加载 {p.provided.join(" · ")}</p>}
      {!!p.skills.length&&<p>依赖 {p.skills.join(" · ")}</p>}
      {value.plugins.includes(p.name)&&p.skills.some(s=>!value.skills.includes(s)&&!p.provided.includes(s))&&
        <p role="alert">请在 Skills 中勾选所需依赖。</p>}
    </section>)}
    {kind==="mcp_tools"&&data.servers.map(s=><section key={s.name}>
      <div className="row"><strong>{s.name}</strong><small>{s.type}</small></div>
      <p>{s.target}</p>
      {s.plugin&&<small>来自 {s.plugin}</small>}
      {probe&&<button type="button" onClick={()=>probe(s)}><Plug/>测试连接并发现工具</button>}
      {s.plugin&&!value.plugins.includes(s.plugin)?<p>先选中关联的 Plugin 才能授权工具。</p>:
        s.tools.length?s.tools.map(tool=><div key={tool} className="ex-item">{check("mcp_tools",s.name+"/"+tool,tool)}</div>):
          <p>{probe?"还没有可选工具，请测试连接。":"请先在扩展中心发现工具。"}</p>}
    </section>)}
    {!(kind==="skills"?data.skills:kind==="plugins"?data.plugins:data.servers).length&&<p>此环境暂无可选的 {names[kind]}。</p>}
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
function Install({install,draft=false}:{draft?:boolean;install:(load:()=>Promise<unknown>)=>void}){
  const [method,set]=useState("folder")
  const [transport,select]=useState("streamable-http")
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const fd=new FormData(e.currentTarget)
    const val=(k:string)=>String(fd.get(k)||"").trim()
    install(async()=>{
      if(method==="github")return {github:val("url")}
      if(method==="skill")return {markdown:val("text")+"\n"}
      if(method==="json"){
        const config=JSON.parse(val("text"))
        if(!config?.mcpServers)throw Error("请提供包含 mcpServers 的 JSON。")
        return {mcpServers:config.mcpServers}
      }
      if(method==="mcp"){
        const token=val("token")
        const config=transport==="stdio"?{type:transport,command:val("command"),args:JSON.parse(val("args")||"[]")}:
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
      <option value="mcp">配置 MCP 服务</option><option value="json">导入 MCP JSON</option>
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
      <label>服务名称<input name="name" required placeholder="project-data"/></label>
      <label>连接类型<select value={transport} onChange={e=>select(e.target.value)}>
        <option value="streamable-http">Streamable HTTP</option><option value="stdio">本机 stdio</option>
      </select></label>
      {transport==="stdio"?<>
        <label>启动命令<input name="command" required placeholder="例如 npx"/></label>
        <label>参数（JSON 数组）<input name="args" placeholder='["-y","package-name"]'/></label>
      </>:<>
        <label>服务地址<input name="url" type="url" required placeholder="https://example.com/mcp"/></label>
        <label>Bearer Token（可选）<input name="token" type="password" autoComplete="off"/></label>
      </>}
    </>}
    <small>仅导入可信包。命令可能在本机执行，密钥请放在 headers 或 env 中。导入后需另行勾选并保存。</small>
    <button className="solid">{draft?"保存草稿":"导入扩展"}</button>
  </form>
}

type Props={project:string;session:string;draft?:Selection;chat:boolean;setDraft:(v?:Selection)=>void}
export function Extensions({project,session,draft,chat,setDraft}:Props){
  const [scope,choose]=useState(chat?"session":"global")
  const [data,load]=useState<Catalog>()
  const [value,change]=useState<Selection>()
  const [busy,lock]=useState(false)
  const [message,info]=useState("")
  const [error,warn]=useState("")
  const [adding,add]=useState(false)
  const [version,updateVersion]=useState(false)
  const pending=scope==="session"&&!session
  const path="extensions?"+new URLSearchParams({
    project:scope==="global"?"":project,session:scope==="session"?session:""
  })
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
      info(reset?"已恢复继承设置":"已保存，下一次任务生效。")
    })
  }
  function probe(s:Server){
    if(!confirm((s.type==="stdio"?"将在运行主机启动命令":"将连接服务")+"\n"+s.target+"\n确认可信并继续？"))return
    act(async()=>{
      const {tools}=await api<{tools:string[]}>("extensions/test",{name:s.name,revision:s.revision,confirmed:true})
      load(d=>d&&({...d,servers:d.servers.map(server=>server.name===s.name?{...server,tools}:server)}))
      info("已连接，发现 "+tools.length+" 个可选工具。")
    })
  }
  return <div className="panel extensions">
    <fieldset disabled={busy}>
      <div className="row"><label>配置范围<select value={scope} onChange={e=>choose(e.target.value)}>
        <option value="global">全局</option>{project&&<option value="project">当前项目</option>}
        <option value="session">{session?"当前会话":"下一个新会话"}</option>
      </select></label>
      {data?.local&&<button className="accent" onClick={()=>{updateVersion(false);add(!adding)}}>{adding?"返回列表":"添加扩展"}</button>}</div>
      {error&&<p role="alert">{error}</p>}{message&&<p role="status"><Check/>{message}</p>}
      {busy&&<p>正在处理…</p>}
      {data&&value&&(adding?<Install draft={version} install={read=>act(async()=>{
        await api("extensions/install"+(version?"?draft=true":""),await read())
        add(false);await refresh();info(version?"草稿已保存，请比较版本并审批。":"已导入。请在列表选择并保存。")
      })}/>:<>
        <p>{data.local?"本机":"服务端"} · {pending&&draft?"新会话":scopeName(data.scope)}设置 · {summary(value)}</p>
        {!data.local&&<small>由部署者安装扩展，此处仅能选择已开放的能力。</small>}
        {data.local&&!chat&&<>
          <button onClick={()=>{updateVersion(true);add(true)}}>提交 Skill 新版本或草稿</button>
          <SkillVersions reload={refresh}/>
        </>}
        <Choices data={data} value={value} change={change} probe={probe}/>
        {data.packages.length>0&&<details><summary>管理已导入的扩展</summary>
          {data.packages.map(item=><div className="row ex-item" key={item.id}>
            <span>{item.name}<small>{item.source}</small></span>
            <button title={"移除 "+item.name} onClick={()=>{
              if(confirm("移除整个扩展包及其授权？相关计划需要重新配置。"))act(async()=>{
                await api("extensions/"+item.id,{},"DELETE");await refresh();info("已移除扩展。")
              })
            }}><Trash2/>移除</button></div>)}</details>}
        <div className="row ex-actions"><button onClick={()=>save(true)}>{scope==="global"?"恢复默认":"恢复继承"}</button>
          <button onClick={()=>change({skills:[],plugins:[],mcp_tools:[]})}>清空</button>
          <button className="solid" onClick={()=>save(false)}>保存选择</button></div>
      </>)}
    </fieldset>
  </div>
}
