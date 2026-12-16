import {useEffect, useRef, useState, type ReactNode} from "react"
import {ArrowUpRight, Boxes, Check, ChevronDown, ChevronRight, LoaderCircle, RotateCw} from "lucide-react"
import "./setup.css"

type Settings={
  path:string;workspace:string;runtime:string;version:string;office:boolean;chatLocked:boolean;imageLocked:boolean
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
const stages={sandbox:"本机执行隔离",python:"Python 和办公依赖",node:"Node.js 和 npm",chromium:"Chromium",office:"LibreOffice"}
const updater:Record<string,string>={dev:"开发版使用源码更新",preview:"预览版",idle:"尚未检查",checking:"检查中",available:"发现新版本",downloading:"正在下载",ready:"重启后更新",current:"已是最新版本",error:"暂时无法获取更新"}
type Stage=keyof typeof stages
const components=Object.keys(stages) as Stage[]
const preparing=new Map<Stage,Promise<void>>()
function prepare(component:Stage){
  if(!preparing.has(component))preparing.set(component,call<void>("prepare",{component}).finally(()=>preparing.delete(component)))
  return preparing.get(component)!
}

type PickerProps={
  kind:"chat"|"image"; value:string; saved:string[]; locked:boolean; credential:string; select:(id:string)=>void
}
function ModelPicker({kind,value,saved,locked,credential,select}:PickerProps){
  const chat=kind==="chat"
  const label=chat?"对话模型":"图像模型（可选）"
  const title=chat?"获取可选模型":"获取可选图像模型"
  const [remote,update]=useState<string[]>([])
  const [loading,wait]=useState(false)
  const [error,warn]=useState("")
  const [open,expand]=useState(false)
  const [query,filter]=useState("")
  const [index,highlight]=useState(0)
  const list=useRef<HTMLDivElement>(null)
  const options=Array.from(new Set([...saved,...remote])).filter(m=>m.toLowerCase().includes(query.trim().toLowerCase()))
  const id=kind+"-models"
  useEffect(()=>{list.current?.children[index]?.scrollIntoView({block:"nearest"})},[index,open,query])
  function show(){
    filter("");highlight(0);expand(true)
  }
  async function refresh(){
    show();wait(true);warn("")
    try{
      const data=await call<{chats?:string[];images?:string[]}>("models",{kind,openrouter:credential})
      const models=chat?data.chats:data.images
      if(!models?.length)throw Error("未找到可用模型，请稍后重试。")
      update(models);highlight(0)
    }catch(e){warn((e as Error).message)}
    finally{wait(false)}
  }
  function choose(m:string){select(m);expand(false)}
  return <div className="model-picker" onBlur={e=>{
    if(!e.currentTarget.contains(e.relatedTarget))expand(false)
  }} onKeyDown={e=>{if(e.key==="Escape")expand(false)}}>
    <div className="row">
      <label htmlFor={kind+"-id"}>{label}</label>
      {locked?<small>由环境变量指定</small>:<button className="refresh" aria-label={error?"重试"+title:undefined} disabled={loading} onClick={refresh}>
        {loading?<LoaderCircle className="spin"/>:<RotateCw/>}{loading?"获取中…":error?"重试获取":remote.length?"刷新列表 · "+remote.length:title}
      </button>}
    </div>
    <div className="model-input">
      <input id={kind+"-id"} disabled={locked} value={value} placeholder={chat?"选择支持工具调用的模型，或输入 ID":"选择模型或输入 ID，留空可停用"}
        onChange={e=>select(e.target.value)} onFocus={()=>expand(false)}
        onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();if(!remote.length&&!loading)void refresh();else show()}}}/>
      {!locked&&<button title={chat?"选择对话模型":"选择图像模型"} aria-expanded={open} onClick={()=>{
        if(open)expand(false)
        else if(!remote.length&&!loading)void refresh()
        else show()
      }}><ChevronDown/></button>}
    </div>
    {error&&<div role="alert">{error} 也可手动填写 ID。</div>}
    {open&&<div className="model-menu">
      <input autoFocus role="combobox" aria-expanded="true" aria-controls={id} aria-label={chat?"搜索对话模型":"搜索图像模型"}
        aria-activedescendant={options[index]?id+"-"+index:undefined} placeholder="搜索名称或供应商" value={query}
        onChange={e=>{filter(e.target.value);highlight(0)}}
        onKeyDown={e=>{
          if(e.nativeEvent.isComposing)return
          if(e.key==="Enter"&&options[index])choose(options[index])
          if(e.key==="ArrowDown"||e.key==="ArrowUp"){
            e.preventDefault()
            highlight(Math.max(0,Math.min(options.length-1,index+(e.key==="ArrowDown"?1:-1))))
          }
        }}/>
      <div role="listbox" id={id} ref={list} aria-label={label+"列表"}>
        {options.map((m,i)=><button role="option" tabIndex={-1} aria-selected={m===value} key={m} id={id+"-"+i}
          className={index===i?"chosen":""} onMouseDown={e=>e.preventDefault()} onClick={()=>choose(m)}>
          {m}{value===m&&<Check/>}</button>)}
      </div>
      {!options.length&&<small>{loading?"正在获取模型…":query?"未找到匹配的模型":"可在上方手动填写模型 ID"}</small>}
    </div>}
  </div>
}

export function Desktop({children}:{children:(settings:()=>void)=>ReactNode}){
  const [s,config]=useState<Settings>()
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
    wait(label);warn("");say("")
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
    config(data)
    if(data.office)tick(p=>({...p,office:"就绪"}))
    if(data.chat&&data.sources.openrouter){
      await call("start")
      ready(true);show(false)
      if(data.runtime!=="开发环境")void background()
    }else show(true)
  })
  useEffect(()=>{
    reload()
    const off=desktop!.onLost(()=>{ready(false);reload()})
    const interval=setInterval(()=>call<Update>("updates").then(version).catch(()=>{}),4000)
    return ()=>{off();clearInterval(interval)}
  },[])
  const settings=()=>{warn("");say("");show(true);tab("模型与密钥")}
  const text=(k:string)=>s?.sources[k]||"未配置"
  const locked=(p:string)=>text(p).endsWith("_API_KEY")
  const action=(name:string)=>run(name,async()=>{
    if(name==="浏览器授权"){
      const data=await call<Settings>("browser")
      config(old=>old?{...old,sources:data.sources}:data)
      input("");say("已连接 OpenRouter。请选择模型并保存。")
    }else if(name==="测试连接"){
      await call("test",{openrouter:key});say("OpenRouter 已验证此密钥。")
    }else if(name==="保存"){
      const value=await call<Settings>("save",{openrouter:key,exa,clearExa:clear,chat:s!.chat,image:s!.image,turns:s!.turns})
      config(value);input("");setExa("");reset(false)
      if(started){location.reload();return}
      ready(true);show(false);if(value.runtime!=="开发环境")void background()
    }else version(await call(name))
  })
  return <>
    {started&&children(settings)}
    {started&&!visible&&(update.state==="ready"||Object.values(progress).includes("需修复")||(!s?.office&&!progress.office))&&
      <button className="health" onClick={()=>{settings();tab("运行环境")}}>{update.state==="ready"?"更新已就绪":"检查运行环境"} <ChevronRight/></button>}
    {(!started||visible)&&<div className="setup"><section>
      <div className="setup-side"><div className="brand"><span><Boxes/></span>Agent Cook</div>
        <h2>{started?"工作台设置":"开始使用"}</h2>
        {["模型与密钥","运行环境"].map(t=><button key={t} className={view===t?"chosen":""} onClick={()=>tab(t)}>{t}</button>)}
        <small>{s?.runtime} {s?.version&&" · v"+s.version}</small>
      </div>
      <div className="setup-content">
        {!s?<><h2>{pending||"检查运行环境"}</h2><p>正在查找本机的 Agent Cook 配置。</p></>:
          view==="模型与密钥"?<>
            <h2>{started?"模型与密钥":"连接 OpenRouter"}</h2>
            <p>任务在本机执行。模型请求会发送到 OpenRouter。</p>
            <label>OpenRouter API Key <small>{text("openrouter")}</small>
              <input type="password" autoComplete="off" value={key} disabled={locked("openrouter")} placeholder={s.sources.openrouter?"已配置，留空保留":"粘贴密钥或使用浏览器授权"} onChange={e=>input(e.target.value)}/></label>
            <div className="row">
              <button className="accent" disabled={!!pending||locked("openrouter")} onClick={()=>action("浏览器授权")}>浏览器授权 <ArrowUpRight/></button>
              <button disabled={!!pending} onClick={()=>action("测试连接")}>测试连接</button>
            </div>
            <ModelPicker kind="chat" value={s.chat} saved={s.chats} locked={s.chatLocked} credential={key}
              select={chat=>config({...s,chat})}/>
            <ModelPicker kind="image" value={s.image} saved={s.images} locked={s.imageLocked} credential={key}
              select={image=>config({...s,image})}/>
            <details><summary>网页搜索和轮次设置</summary>
              <label>Exa API Key（可选）<small>{text("exa")}</small>
                <input type="password" autoComplete="off" disabled={clear||locked("exa")} value={exa} onChange={e=>setExa(e.target.value)} placeholder="用于网页搜索和抓取"/></label>
              {s.sources.exa&&!locked("exa")&&<label><input type="checkbox" checked={clear} onChange={e=>reset(e.target.checked)}/>移除已存的 Exa 密钥</label>}
              <label>主循环轮次上限<input type="number" min={1} max={10000} value={s.turns} onChange={e=>config({...s,turns:+e.target.value})}/></label>
            </details>
            <small>优先使用系统凭据库。不可用时保存在仅当前用户可读的配置文件中。浏览器授权成功会直接保存密钥。</small>
          </>:<>
            <h2>本地运行环境</h2>
            <p>文件工具按需使用这些组件。安装系统软件时可能出现授权提示。</p>
            {components.map(k=><div key={k} className="stage">
              <b>{stages[k]}</b><small>{progress[k]||"待准备"}</small>
              <button disabled={progress[k]==="准备中"} onClick={()=>install(k)}>{progress[k]==="就绪"?<Check/>:null}{progress[k]?"重新检查":"准备"}</button></div>)}
            {progress.sandbox==="需修复"&&<p>请检查系统是否允许本机执行隔离。Ubuntu 建议使用 DEB 安装包，以便自动安装 Bubblewrap 依赖。</p>}
            <button onClick={()=>call("officeSite")}>打开 LibreOffice 安装页面 <ArrowUpRight/></button>
            <p>工作区 · {s.workspace}<br/>配置 · {s.path}</p>
            <div className="row"><span>{updater[update.state]} {update.message}</span>
              <button disabled={!!pending} onClick={()=>action(update.state==="ready"?"install":"check")}>{update.state==="ready"?"重启并安装":update.state==="preview"?"查看新版本":"检查更新"}</button></div>
          </>}
        {pending&&<div><LoaderCircle className="spin"/> {pending}…</div>}
        {message&&<p role="status">{message}</p>}
        {error&&<div role="alert">{error}<button onClick={reload} disabled={!!pending}>重试</button></div>}
        <div className="row">
          {started&&<button disabled={!!pending} onClick={()=>{setExa("");input("");reset(false);show(false);call<Settings>("status").then(config).catch(()=>{})}}>返回工作台</button>}
          {s&&view==="模型与密钥"&&<button className="solid" disabled={!!pending||!s.chat.trim()||(!key&&!s.sources.openrouter)} onClick={()=>action("保存")}>
            {started?"保存并重载工作台":"进入工作台"}<ChevronRight/></button>}
        </div>
      </div>
    </section></div>}
  </>
}
