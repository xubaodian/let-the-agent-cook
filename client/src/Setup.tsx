import {useEffect, useRef, useState, type ReactNode} from "react"
import {ArrowUpRight, Boxes, Check, ChevronDown, ChevronRight, LoaderCircle, RotateCw, Plus, X} from "lucide-react"
import {OptionList,modelOptions} from "./Select"
import {DefaultEffort,effortOptions,type Efforts,type Reasoning,type Support} from "./Reasoning"
import "./setup.css"

const providers={openrouter:"OpenRouter",chatgpt:"ChatGPT",openai:"OpenAI API"}
type Provider=keyof typeof providers
type Account={id:string;label:string;connected:boolean;signedIn:boolean}
type Settings={
  provider?:Provider;account?:string;accounts?:Account[];revoked?:boolean
  chatEfforts?:Efforts;continuation?:boolean;openaiStore?:boolean
  path:string;workspace:string;runtime:string;version:string;office:boolean;blender?:boolean;chatLocked:boolean;imageLocked:boolean
  sources:Record<string,string|null>;chat:string;image:string;chats:string[];images:string[];turns:number
}
type Update={state:string;message?:string}
declare global {
  interface Window {
    cook?:{call:(input:unknown)=>Promise<unknown>;onLost:(cb:()=>void)=>()=>void}
  }
}
export const desktop=window.cook
export async function call<T>(action:string,params:object={}):Promise<T>{
  try{return await desktop!.call({action,...params}) as T}
  catch(e){throw Error(String(e).split("Error: ").pop())}
}
function BlenderSetup({installed}:{installed:boolean}){
  const [checking,setChecking]=useState(false)
  const [status,report]=useState("")
  const [error,warn]=useState("")
  async function check(){
    setChecking(true);warn("");report("")
    try{
      const result=await call<{version:string}>("prepare",{component:"blender"})
      report([result.version,"GLB 导出成功"].filter(Boolean).join(" · "))
    }catch(e){warn((e as Error).message)}
    finally{setChecking(false)}
  }
  return <>
    <div className="stage">
      <b>Blender · 可选</b>
      <small role="status">{checking?"正在导出测试场景…":error?"检查失败":status||(installed?"已检测到":"未检测到")}</small>
      <button disabled={checking} onClick={check}>{checking?<LoaderCircle className="spin"/>:status?<Check/>:null}检查 3D 环境</button>
    </div>
    {error&&<small role="alert">{error}</small>}
    <p>在系统默认目录安装 Blender 后，检查本地沙箱能否运行建模脚本并导出 GLB。其他任务无需安装。</p>
    <button onClick={()=>call("blenderSite")}>下载 Blender <ArrowUpRight/></button>
  </>
}

const stages={sandbox:"本机执行隔离",python:"Python 和办公依赖",node:"Node.js 和 npm",chromium:"Chromium",office:"LibreOffice"}
const updater:Record<string,string>={dev:"开发版使用源码更新",preview:"预览版",idle:"尚未检查",checking:"检查中",available:"发现新版本",downloading:"正在下载",ready:"重启后更新",current:"已是最新版本",error:"暂时无法获取更新"}
type Stage=keyof typeof stages
const components=Object.keys(stages) as Stage[]
const preparing=new Map<Stage,Promise<void>>()
function prepare(component:Stage){
  if(!preparing.has(component))preparing.set(component,call<void>("prepare",{component}).finally(()=>preparing.delete(component)))
  return preparing.get(component)!
}

type ModelList={modelLabels?:Record<string,string>;chats?:string[];images?:string[];supportedEfforts?:Support}
type PickerProps={
  fetchModels:()=>Promise<ModelList>
  projectImages?:boolean
  labels?:Record<string,string>;choices?:string[]
  kind:"chat"|"image"; value:string; saved:string[]; locked:boolean; select:(id:string)=>void;list:(ids:string[])=>void
}
function ModelPicker({kind,value,saved,locked,select,list,fetchModels,projectImages,labels,choices}:PickerProps){
  const chat=kind==="chat"
  const label=chat?"对话模型":"图像模型（可选）"
  const title=chat?"获取可选模型":"获取可选图像模型"
  const [remote,update]=useState<string[]>([])
  const [loading,wait]=useState(false)
  const [error,warn]=useState("")
  const [open,expand]=useState(false)
  const field=useRef<HTMLInputElement>(null)
  const options=modelOptions(Array.from(new Set(choices||[...saved,...remote]))).map(o=>({
    ...o,label:labels?.[o.value]||o.value
  }))
  const id=value.trim()
  const valid=!!id&&!/\s/.test(id)&&id.length<=300
  function show(){expand(true)}
  function close(){expand(false);field.current?.focus()}
  async function refresh(){
    show();wait(true);warn("")
    try{
      const data=await fetchModels()
      const models=chat?data.chats:data.images
      if(!models?.length)throw Error(projectImages?"当前项目未返回 GPT Image 模型，请检查项目权限。":"未找到可用模型，请稍后重试。")
      update(models)
    }catch(e){warn((e as Error).message)}
    finally{wait(false)}
  }
  function choose(m:string){
    if(!saved.includes(m))list([...saved,m])
    select(m);close()
  }
  return <div className="model-picker" onBlur={e=>{
    if(!e.currentTarget.contains(e.relatedTarget))expand(false)
  }} onKeyDown={e=>{if(e.key==="Escape"&&open)close()}}>
    <div className="row">
      <label htmlFor={kind+"-id"}>{label}</label>
      {locked?<small>由环境变量指定</small>:<button className="refresh" aria-label={error?"重试"+title:undefined} aria-disabled={loading} onClick={()=>{if(!loading)void refresh()}}>
        {loading?<LoaderCircle className="spin"/>:<RotateCw/>}{loading?"获取中…":error?"重试获取":remote.length?"刷新列表 · "+remote.length:title}
      </button>}
    </div>
    <div className="model-input">
      <input ref={field} id={kind+"-id"} maxLength={300} disabled={locked} value={value} placeholder={chat?"选择支持工具调用的模型，或输入 ID":projectImages?"选择项目可用的 GPT Image 模型":"选择模型或输入 ID，留空不设默认"}
        onChange={e=>select(e.target.value)} onFocus={()=>expand(false)}
        onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();if(!remote.length&&!loading)void refresh();else show()}}}/>
      {!locked&&<button title={chat?"选择对话模型":"选择图像模型"} aria-expanded={open} onClick={()=>{
        if(open)expand(false)
        else if(!remote.length&&!loading)void refresh()
        else show()
      }}><ChevronDown/></button>}
    </div>
    {error&&<div role="alert">{error}{!projectImages&&" 也可手动填写 ID。"}</div>}
    {open&&<OptionList label={chat?"对话模型":"图像模型"} options={options} value={value} choose={choose} close={close} loading={loading}/>}
    {!locked&&<>
      {id&&!valid&&<small role="alert">模型 ID 不能包含空白字符。</small>}
      <div className="catalog">
        {saved.map(m=><span className={id===m?"current":""} key={m}>
          <button title={"设为默认 · "+m} aria-pressed={id===m} onClick={()=>select(m)}>
            {id===m&&<Check/>}<span>{m}</span></button>
          <button aria-label={"移除 "+m} onClick={()=>{
            list(saved.filter(n=>n!==m))
            if(m===id)select(chat?saved.find(n=>n!==m)||"":"")
          }}><X/></button>
        </span>)}
        {valid&&!saved.includes(id)&&<button className="accent" onClick={()=>choose(id)}><Plus/>加入列表</button>}
        {!chat&&id&&<button onClick={()=>select("")}>清除默认</button>}
      </div>
    </>}
  </div>
}

export function Desktop({children}:{children:(settings:(view?:"models"|"runtime"|"search")=>void,guide:boolean,reasoning?:Reasoning)=>ReactNode}){
  const [s,config]=useState<Settings>()
  const initial=useRef<Settings|undefined>(undefined)
  const active=useRef<Settings|undefined>(undefined)
  const provider=s?.provider||"openrouter"
  const plan=provider==="chatgpt"
  const account=s?.accounts?.find(a=>a.id===s.account)
  const [labels,setLabels]=useState<Record<string,string>>({})
  const [choices,setChoices]=useState<string[]>()
  const [welcome,welcomeFor]=useState("")
  const [supported,setSupported]=useState<Support>({})
  const generation=useRef(0)
  function resetModels(){
    generation.current++
    setSupported({});setLabels({});setChoices(undefined)
  }
  async function fetchChats(credential="",profile=s){
    const token=++generation.current
    const target=profile?.provider||"openrouter"
    const data=await call<ModelList>("models",{kind:"chat",provider:target,account:profile?.account,
      ...(target==="chatgpt"?{}:{[target]:credential}),includeReasoning:true})
    if(token===generation.current){
      setSupported(data.supportedEfforts||{});setLabels(data.modelLabels||{})
      if(target==="chatgpt")setChoices(data.chats)
    }
    return data
  }
  const [retry,retryAction]=useState("")
  const [guide,guideOn]=useState(true)
  const [first,firstRun]=useState(false)
  function receive(data:Settings){initial.current=data;config(data)}
  function changes(data:Settings){
    const diff=(before:string[],after:string[])=>({
      add:after.filter(v=>!before.includes(v)),remove:before.filter(v=>!after.includes(v))
    })
    const chat=diff(initial.current!.chats,data.chats)
    return plan?{chat}:{chat,image:diff(initial.current!.images,data.images)}
  }
  function effortChanges(data:Settings){
    if(data.chatLocked)return {}
    const before=initial.current?.chatEfforts||{}
    const after=data.chatEfforts||{}
    const names=new Set([...data.chats,data.chat.trim()])
    return Object.fromEntries(Object.entries(after).filter(([model,value])=>
      names.has(model)&&value!==before[model]))
  }
  const [pending,wait]=useState("")
  const [message,say]=useState("")
  const [error,warn]=useState("")
  const [started,ready]=useState(false)
  const [visible,show]=useState(false)
  const [view,tab]=useState("模型与密钥")
  const [key,input]=useState("")
  const [exa,setExa]=useState("")
  const [clear,reset]=useState(false)
  const [update,version]=useState<Update>({state:"idle"})
  const [progress,tick]=useState<Record<string,string>>({})
  async function run(label:string,fn:()=>Promise<void>){
    wait(label);retryAction(label);warn("");say("")
    try{await fn()}catch(e){warn((e as Error).message);show(true)}finally{wait("")}
  }
  async function install(step:Stage){
    tick(old=>({...old,[step]:"准备中"}))
    try{await prepare(step);tick(old=>({...old,[step]:"就绪"}))}
    catch{tick(old=>({...old,[step]:"需修复"}))}
  }
  async function background(){
    for(const step of ["sandbox","python","node","chromium"] as const)await install(step)
  }
  const reload=()=>run("检查本机配置",async()=>{
    const data=await call<Settings>("status")
    active.current=data;receive(data)
    if(data.office)tick(p=>({...p,office:"就绪"}))
    if(data.chat&&data.sources[data.provider||"openrouter"]){
      await call("start")
      ready(true);show(false)
      if(data.chatEfforts)void fetchChats("",data).catch(()=>{})
      if(data.runtime!=="开发环境")void background()
    }else show(true)
  })
  useEffect(()=>{
    reload()
    const off=desktop!.onLost(()=>{ready(false);reload()})
    const interval=setInterval(()=>call<Update>("updates").then(version).catch(()=>{}),4000)
    return ()=>{off();clearInterval(interval)}
  },[])
  const settings=(view:"models"|"runtime"|"search"="models")=>{
    warn("");say("");show(true);tab(view==="runtime"?"运行环境":view==="search"?"网页搜索":"模型与密钥")
  }
  const text=(k:string)=>s?.sources[k]||"未配置"
  const locked=(p:string)=>text(p).endsWith("_API_KEY")
  function selectProfile(data:Settings){
    resetModels();input("");receive(data)
    if(data.provider==="chatgpt"&&data.sources.chatgpt)void fetchChats("",data).catch(e=>warn(e.message))
  }
  const switchTo=(next:Provider,slot?:string)=>run("切换接入方式",async()=>{
    const data=await call<Settings>("profile",{provider:next,account:slot})
    selectProfile({...data,turns:s!.turns})
  })
  const credentials={provider,account:s?.account,...(plan?{}:{[provider]:key})}
  const action=(name:string)=>run(name,async()=>{
    if(name==="登录 ChatGPT"||name==="添加账号"){
      const data=await call<Settings>("chatgptLogin",{provider:"chatgpt",account:name==="添加账号"?"":s?.account||""})
      selectProfile({...data,turns:s!.turns})
      if(!data.sources.chatgpt){
        say("已登录，但未授权使用套餐。请重新授权或选择其他接入方式。")
      }else{
        say("已授权使用 ChatGPT 套餐。请选择模型并保存。")
        if(!localStorage.getItem("cook.planNotice"))welcomeFor(data.sources.chatgpt)
      }
      return
    }
    if(name==="退出登录"){
      const data=await call<Settings>("chatgptLogout",{provider,account:s?.account})
      if(active.current?.provider==="chatgpt"&&active.current.account===s?.account)ready(false)
      selectProfile({...data,turns:s!.turns})
      say(data.revoked?"已退出登录。":"已清除本机登录。未确认远程撤销，请在 ChatGPT 设置中断开连接。")
      return
    }
    if(name==="浏览器授权"){
      const data=await call<Settings>("browser")
      config(old=>old?{...old,sources:data.sources}:data)
      input("");say("已连接 OpenRouter。请选择模型并保存。")
    }else if(name==="测试连接"){
      await call("test",credentials);say(providers[provider]+" 连接正常。")
    }else if(name==="保存"){
      const value=await call<Settings>("save",{...credentials,continuation:s!.continuation,openaiStore:s!.openaiStore,exa,clearExa:clear,chat:s!.chat,...(plan?{}:{image:s!.image}),turns:s!.turns,modelChanges:changes(s!),effortChanges:effortChanges(s!)})
      active.current=value;receive(value);input("");setExa("");reset(false)
      if(started){location.reload();return}
      firstRun(guide);ready(true);show(false)
      if(value.chatEfforts&&!Object.keys(supported).length)void fetchChats("",value).catch(()=>{})
      if(value.runtime!=="开发环境")void background()
    }else version(await call(name))
  })
  const chatId=s?.chat.trim()||""
  const defaults=active.current?.chatEfforts
  return <>
    {started&&<div className="app-content" inert={visible}>{children(settings,first,defaults?{defaults,supported,labels,provider:active.current?.provider}:undefined)}</div>}
    {started&&!visible&&(update.state==="ready"||Object.values(progress).includes("需修复")||(!s?.office&&!progress.office))&&
      <button className="health" onClick={()=>{settings();tab("运行环境")}}>{update.state==="ready"?"更新已就绪":"检查运行环境"} <ChevronRight/></button>}
    {(!started||visible)&&<div className="setup"><section>
      <div className="setup-side"><div className="brand"><span><Boxes/></span>Agent Cook</div>
        <h2>{started?"工作台设置":"开始使用"}</h2>
        {(started?[view]:["模型与密钥","运行环境","网页搜索"]).map(t=><button key={t} className={view===t?"chosen":""} onClick={()=>tab(t)}>{t}</button>)}
        {!started&&<ol className="setup-path"><li>连接账号，选择模型</li><li>选择想体验的功能</li><li>跟随指引创建任务</li></ol>}
        <small>{s?.runtime} {s?.version&&" · v"+s.version}</small>
      </div>
      <div className="setup-content">
        {!s?<><h2>{pending||"检查运行环境"}</h2><p>正在查找本机的 Agent Cook 配置。</p></>:
          view==="模型与密钥"?<>
            <h2>{started?"模型与密钥":"连接 "+providers[provider]}</h2>
            <div className="provider-tabs" role="group" aria-label="对话接入方式">
              {(Object.keys(providers) as Provider[]).map(id=>
                <button key={id} disabled={!!pending} aria-pressed={id===provider} onClick={()=>{if(id!==provider)void switchTo(id)}}>
                  {providers[id]}{s.sources[id]&&<Check aria-label="已连接"/>}
                </button>)}
            </div>
            {plan?<div className="plan-account">
              <p>对话使用 ChatGPT 套餐。此接入方式暂不支持生图，达到上限时不会切换到付费 API。</p>
              {!!s.accounts?.length&&<select aria-label="ChatGPT 账号" value={s.account||""} disabled={!!pending}
                onChange={e=>switchTo("chatgpt",e.target.value)}>
                {!s.account&&<option value="">选择已添加的账号</option>}
                {s.accounts.map(a=><option key={a.id} value={a.id}>{a.label} · {a.connected?"已授权":a.signedIn?"待授权":"已退出"}</option>)}
              </select>}
              <div className="row">
                <button className="accent" disabled={!!pending} onClick={()=>action("登录 ChatGPT")}>
                  {account?.connected?"重新授权":account?.signedIn?"授权使用套餐":"使用 ChatGPT 登录"} <ArrowUpRight/>
                </button>
                {account&&<button disabled={!!pending} onClick={()=>action("添加账号")}>添加账号</button>}
                {account?.signedIn&&<button disabled={!!pending} onClick={()=>action("退出登录")}>退出登录</button>}
                <button disabled={!!pending} onClick={()=>call("manageUsage").catch(e=>warn(e.message))}>管理用量 <ArrowUpRight/></button>
              </div>
              <small>请在系统浏览器中允许 Agent Cook 使用你的套餐。对话和后台任务都会消耗用量。</small>
            </div>:<>
              <p>{provider==="openai"?"对话和生图都使用当前 OpenAI 项目的 API Key，按用量计费。":"任务在本机执行。对话和生图共用 OpenRouter 密钥。"}</p>
              <label>{provider==="openai"?"OpenAI":"OpenRouter"} API Key <small>{text(provider)}</small>
                <input type="password" autoComplete="off" value={key} disabled={locked(provider)}
                  placeholder={s.sources[provider]?"已配置，留空保留":provider==="openai"?"粘贴 OpenAI 项目密钥":"粘贴密钥或使用浏览器授权"}
                  onChange={e=>{input(e.target.value);resetModels()}}/></label>
              <div className="row">
                {provider==="openrouter"?<button className="accent" disabled={!!pending||locked("openrouter")} onClick={()=>action("浏览器授权")}>浏览器授权 <ArrowUpRight/></button>:
                  <button className="accent" onClick={()=>call("openaiKeys").catch(e=>warn(e.message))}>获取 OpenAI 密钥 <ArrowUpRight/></button>}
                <button disabled={!!pending} onClick={()=>action("测试连接")}>测试连接</button>
              </div>
            </>}
            <div className="catalog-head"><strong>可用模型</strong><small>选中即为默认。可添加多个模型，发送前随时切换。</small></div>
            <ModelPicker key={provider+(s.account||"")} labels={labels} choices={plan?choices:undefined} kind="chat" value={s.chat} saved={s.chats} locked={s.chatLocked} fetchModels={()=>fetchChats(key)}
              select={chat=>config(old=>({...old!,chat}))} list={chats=>config(old=>({...old!,chats}))}/>
            {s.chatEfforts&&chatId&&!s.chatLocked&&<DefaultEffort selection={effortOptions(chatId,supported,s.chatEfforts[chatId])}
              choose={level=>config(old=>({...old!,chatEfforts:{...old!.chatEfforts,[chatId]:level}}))}/>}
            {provider!=="openrouter"&&s.continuation!==undefined&&<div>
              <label><input type="checkbox" checked={s.continuation} onChange={e=>{
                const continuation=e.target.checked
                config(old=>({...old!,continuation}))
              }}/>同一任务内使用增量续接</label>
              <small>ChatGPT 和 OpenAI API 共用。连接可用时只发送新增内容，历史输入仍计入用量。</small>
              {provider==="openai"&&s.continuation&&<>
                <label><input type="checkbox" checked={!!s.openaiStore} onChange={e=>{
                  const openaiStore=e.target.checked
                  config(old=>({...old!,openaiStore}))
                }}/>允许 OpenAI API 保存响应以跨任务续接</label>
                <small>开启后，输入和输出将按 API 项目的数据策略保存。仅在同一会话、模型、密钥和上下文匹配时续接。</small>
              </>}
            </div>}
            {!plan&&<>
              <ModelPicker key={"image-"+provider} kind="image" value={s.image} saved={s.images} locked={s.imageLocked}
                projectImages={provider==="openai"} fetchModels={()=>call<ModelList>("models",{...credentials,kind:"image"})}
                select={image=>config(old=>({...old!,image}))} list={images=>config(old=>({...old!,images}))}/>
              {provider==="openai"&&<small>图片由 OpenAI API 单独计费。留空默认关闭，也可发送前按需选择。</small>}
            </>}
            <details><summary>轮次设置</summary>
              <label>主循环轮次上限<input type="number" min={1} max={10000} value={s.turns} onChange={e=>config({...s,turns:+e.target.value})}/></label>
            </details>
            <small>优先使用系统凭据库。不可用时保存在仅当前用户可读的配置文件中。浏览器授权成功会保存本机登录，保存设置后切换服务。</small>
          </>:view==="网页搜索"?<>
            <h2>Exa 网页搜索</h2>
            <p>连接后可在任务中搜索和抓取公开网页。搜索请求将发送给 Exa。</p>
              <label>Exa API Key（可选）<small>{text("exa")}</small>
                <input type="password" autoComplete="off" disabled={clear||locked("exa")} value={exa} onChange={e=>setExa(e.target.value)} placeholder="用于网页搜索和抓取"/></label>
              {s.sources.exa&&!locked("exa")&&<label><input type="checkbox" checked={clear} onChange={e=>reset(e.target.checked)}/>移除已存的 Exa 密钥</label>}
            {!started&&<button className="accent" onClick={()=>tab("模型与密钥")}>返回模型设置并继续</button>}
          </>:<>
            <h2>本地运行环境</h2>
            <p>文件工具按需使用这些组件。安装系统软件时可能出现授权提示。</p>
            {components.map(k=><div key={k} className="stage">
              <b>{stages[k]}</b><small>{progress[k]||"待准备"}</small>
              <button disabled={progress[k]==="准备中"} onClick={()=>install(k)}>{progress[k]==="就绪"?<Check/>:null}{progress[k]?"重新检查":"准备"}</button></div>)}
            {progress.sandbox==="需修复"&&<p>请检查系统是否允许本机执行隔离。Ubuntu 建议使用 DEB 安装包，以便自动安装 Bubblewrap 依赖。</p>}
            <button onClick={()=>call("officeSite")}>打开 LibreOffice 安装页面 <ArrowUpRight/></button>
            {s.blender!==undefined&&<BlenderSetup installed={s.blender}/>}
            <p>工作区 · {s.workspace}<br/>配置 · {s.path}</p>
            <div className="row"><span>{updater[update.state]} {update.message}</span>
              <button disabled={!!pending} onClick={()=>action(update.state==="ready"?"install":"check")}>{update.state==="ready"?"重启并安装":update.state==="preview"?"查看新版本":"检查更新"}</button></div>
          </>}
        {pending&&<div><LoaderCircle className="spin"/> {pending}…</div>}
        {message&&<p role="status">{message}</p>}
        {error&&<div role="alert">{error}<button onClick={()=>retry==="检查本机配置"?reload():retry==="保存搜索"?warn(""):action(retry)} disabled={!!pending}>重试</button></div>}
      </div>
      <div className="row setup-actions">
        {!started&&s&&view==="模型与密钥"&&<label><input type="checkbox" checked={guide} onChange={e=>guideOn(e.target.checked)}/>进入后开启新手引导</label>}
        {started&&<button disabled={!!pending} onClick={()=>{setExa("");input("");reset(false);show(false);resetModels()
          if(active.current){receive(active.current);void fetchChats("",active.current).catch(()=>{})}
        }}>返回工作台</button>}
        {s&&started&&view==="网页搜索"&&<button className="solid" disabled={!!pending||(!exa.trim()&&!clear)}
          onClick={()=>run("保存搜索",async()=>{await call("saveSearch",{exa,clearExa:clear});location.reload()})}>保存并重载工作台</button>}
        {s&&view==="模型与密钥"&&<button className="solid" disabled={!!pending||!s.chat.trim()||/\s/.test(s.chat.trim()+(plan?"":s.image.trim()))||(!key.trim()&&!s.sources[provider])} onClick={()=>action("保存")}>
          {started?"保存并重载工作台":"进入工作台"}<ChevronRight/></button>}
      </div>
    </section></div>}
    {welcome&&<div className="plan-welcome"><div role="dialog" aria-modal="true" aria-label="使用 ChatGPT 套餐">
      <strong>已授权使用 ChatGPT 套餐</strong>
      <p>{welcome}</p><p>保存后，对话和后台任务会使用你的套餐。你可以在 ChatGPT 设置中为 Agent Cook 设置每周用量上限。</p>
      <div className="row"><button onClick={()=>call("manageUsage").catch(e=>warn(e.message))}>管理用量 <ArrowUpRight/></button>
        <button className="solid" autoFocus onClick={()=>{welcomeFor("");localStorage.setItem("cook.planNotice","1")}}>知道了</button></div>
    </div></div>}
  </>
}
