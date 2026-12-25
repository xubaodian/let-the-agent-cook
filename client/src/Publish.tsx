import {useEffect, useRef, useState} from "react"
import {createPortal} from "react-dom"
import {Check, CloudUpload, Copy, ExternalLink, Settings2, X} from "lucide-react"
import {api, type Asset, type PublicationRequest, type Run} from "./api"
import "./publish.css"

import {PublishConnections,type Settings} from "./PublishConnections"
type Version={revision:string;title:string;created:string;original:number}
type Draft={
  account?:string;repo?:string;existing?:boolean;original?:boolean;slug:string;title:string;summary:string;kind:"website"|"game"|"slides";ticket:string;cover:string;
  revision:string;withOriginal:string|null;omittedOriginal?:boolean;files:{name:string;bytes:number}[];versions:Version[];current:string|null;url:string|null
}
export type Receipt={title?:string;slug?:string;automatic?:boolean;status:keyof typeof messages;url:string;revision:string;pr?:string;detail?:string;error?:string}
const messages={
  published:"作品已上线，已验证首页",pending:"作品展变更已提交，等待合并",
  ci_failed:"CI 检查失败，未自动合并",changed:"作品或 PR 已变化，已停止自动合并",
  expired:"已停止等待 CI，请查看 PR",blocked:"无法自动合并，请检查权限、冲突或审核要求",
  pages_pending:"目录已合并，主站尚未验证",
  listed:"作品展已收录，已验证详情页",merged:"目录已合并，请检查主站部署",absent:"作品不在主站目录中",
  listing_failed:"作品已上线，收录请求未完成",unverified:"已上传，尚未验证首页，请稍后重试"
}
const root="publications/"
type Done=(receipt:Receipt)=>void
type Source=Pick<Asset,"id"|"name"|"run">
function PublishDialog({file,close,intent,done}:{file:Source;close:()=>void;intent?:PublicationRequest;done:Done}){
  const modal=useRef<HTMLDialogElement>(null)
  const ticket=useRef("")
  const [settings,setSettings]=useState<Settings>()
  const [config,configure]=useState(false)
  const [busy,wait]=useState("")
  const [error,fail]=useState("")
  const [draft,preview]=useState<Draft>()
  const [initial,finish]=useState<Receipt>()
  const receipt=useReceipt(file.run,initial)
  const [copied,copy]=useState(false)
  const [original,include]=useState(false)
  const [listing,list]=useState(false)
  const [remove,unlist]=useState(false)
  const [version,restore]=useState("")
  const [slug,setSlug]=useState("")
  const [title,setTitle]=useState(file.name.split("/").pop()!.replace(/\.[^.]+$/,"").slice(0,100))
  const [summary,setSummary]=useState("")
  const [game,setGame]=useState(false)
  const bundle=!!intent||file.name.endsWith(".publish.zip")
  const ppt=/\.pptx$/i.test(file.name)
  const editable=!!window.cook&&settings?.editable
  function release(){
    if(ticket.current)void api(root+ticket.current,{},"DELETE").catch(()=>{})
    ticket.current=""
  }
  function reset(){
    release()
    preview(undefined);finish(undefined);copy(false);include(false);list(false);unlist(false);restore("");fail("")
  }
  useEffect(()=>{
    const el=modal.current!
    el.showModal()
    let active=true
    api<Settings>(root+"settings").then(value=>{
      if(!active)return
      setSettings(value)
      if(intent)void review()
    })
      .catch(()=>fail("连接发布服务失败，请检查服务版本。"))
    return ()=>{active=false;release();el.close()}
  },[])
  async function perform(label:string,fn:()=>Promise<void>){
    wait(label);fail("")
    try{await fn()}catch(e){fail(e instanceof Error?e.message:"操作失败，请重试。")}
    finally{wait("")}
  }
  function review(historical?:Version){
    return perform("正在生成本地预览…",async()=>{
      release()
      const data=await api<Draft>(root+"preview",{
        run:file.run,...(intent?{from_chat:true}:{artifact:file.id}),...(!bundle?{slug,title,summary,game}:{}),
        ...(historical?{version:historical.revision,slug:draft?.slug}:{})
      })
      if(!modal.current){void api(root+data.ticket,{},"DELETE").catch(()=>{});return}
      ticket.current=data.ticket
      preview(data);restore(historical?.revision||"");unlist(false);include(!!data.original||Boolean(historical?.original&&data.withOriginal));list(!!data.existing)
    })
  }
  const revision=original?draft?.withOriginal:draft?.revision
  const changing=!!draft?.current&&draft.current!==revision
  const scope=draft?.existing?"确认收录到作品展":listing?"确认公开发布并收录":remove?"提交下架 PR":version?"确认回滚并公开":changing?"确认更新公开版本":"确认公开发布"
  return <dialog ref={modal} className="publish" aria-label="发布作品" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
    <header><CloudUpload/><b>{intent?.existing?"收录已上线作品":"发布作品"}</b>
      {editable&&!config&&!receipt&&<button disabled={!!busy} aria-label="发布连接" onClick={()=>{reset();configure(true)}}><Settings2/></button>}
      <button disabled={!!busy} aria-label="关闭发布" onClick={close}><X/></button>
    </header>
    {settings&&config&&editable?<div>
      <PublishConnections changed={setSettings}/>
      <button className="accent" onClick={()=>{configure(false);if(intent)void review()}}>返回发布</button>
    </div>:receipt?<section>
      <h3>{statusText(receipt)}</h3>
      <div className="pub-link"><a target="_blank" rel="noreferrer" href={receipt.url}>{receipt.url}</a>
        <button aria-label="复制作品链接" onClick={()=>navigator.clipboard.writeText(receipt.url).then(()=>copy(true)).catch(()=>fail("请手动复制链接。"))}>{copied?<Check/>:<Copy/>}</button>
      </div>
      {receipt.pr&&<a href={receipt.pr} target="_blank" rel="noreferrer">查看 GitHub PR <ExternalLink/></a>}
      {receipt.detail&&<a href={receipt.detail} target="_blank" rel="noreferrer">打开作品展详情 <ExternalLink/></a>}
      <small>版本 {receipt.revision?.slice(0,12)}</small>
      {receipt.error&&<p>{receipt.error}</p>}
      {remove&&<p>此操作仅移除展览条目，作品网址仍然可用。</p>}
      {intent?<button className="accent" onClick={close}>完成</button>:<button className="accent" onClick={reset}>返回发布与版本管理</button>}
    </section>:settings&&!draft?<form onSubmit={e=>{e.preventDefault();void review()}}>
      <strong>{file.name}</strong>
      {!bundle&&<>
        <label>作品短名<input required maxLength={40} pattern="[a-z0-9]+(-[a-z0-9]+)*" placeholder="my-first-work" value={slug} onChange={e=>setSlug(e.target.value)}/></label>
        <label>标题<input required maxLength={100} value={title} onChange={e=>setTitle(e.target.value)}/></label>
        <label>简介<input required maxLength={300} value={summary} onChange={e=>setSummary(e.target.value)}/></label>
        {!ppt&&<label><input type="checkbox" checked={game} onChange={e=>setGame(e.target.checked)}/>这是一个游戏</label>}
      </>}
      <small>{bundle?"先检查发布包的封面和文件。":ppt?"在离线环境把文稿渲染为图片，默认不上传源文件。":"仅适用于独立 HTML。多文件网站请让 Agent 准备发布包。"}</small>
      <button className="solid" disabled={!!busy}>检查发布内容</button>
    </form>:settings&&draft?<section>
      <img src={draft.cover} alt="作品封面"/>
      <strong>{draft.title}</strong><p>{draft.summary}</p>
      <small>Cloudflare · {(draft.account??settings.account)||"未连接"} · {draft.slug}</small>
      {draft.existing&&<p>仅收录已验证的线上版本，不重新上传或替换文件。</p>}
      {intent?.action==="gallery"&&!draft.existing&&!listing&&<p>要加入作品展，请勾选下方收录选项。直接发布只生成独立网址。</p>}
      {draft.url&&<a href={draft.url} target="_blank" rel="noreferrer">当前作品 {draft.url}</a>}
      <details><summary>公开文件 · {draft.files.length+(original?1:0)} 项 · {(draft.files.reduce((n,f)=>n+f.bytes,0)/1048576).toFixed(1)} MiB{original?"（另含原件）":""}</summary>
        <ul>{draft.files.map(f=><li key={f.name}>{f.name} · {Math.ceil(f.bytes/1024)} KB</li>)}{original&&<li>slides.pptx · 原始文稿</li>}</ul>
      </details>
      {draft.omittedOriginal&&<small>原件和预览合计超过限制，本次只可发布渲染后的页面。</small>}
      {draft.withOriginal&&!draft.existing&&<label><input type="checkbox" checked={original} disabled={remove} onChange={e=>include(e.target.checked)}/>公开原始 PPTX（请检查隐藏页、备注和嵌入数据）</label>}
      {settings.gallery?draft.existing?<strong>作品展仓库 · {draft.repo}</strong>:<label><input type="checkbox" disabled={remove} checked={listing} onChange={e=>list(e.target.checked)}/>收录到作品展 · {draft.repo??settings.repo}</label>:
        <small>配置 GitHub 发布连接后可提交作品展收录。</small>}
      {listing&&<small>将公开封面、标题、简介和链接。收录 PR 通过 CI 后自动合并，退出客户端会暂停跟进，重启后继续。</small>}
      {!intent&&settings.gallery&&draft.current===revision&&!listing&&<label><input type="checkbox" checked={remove} onChange={e=>unlist(e.target.checked)}/>仅从 {settings.repo} 下架，保留网址</label>}
      {!intent&&!!draft.versions.length&&<details><summary>发布历史 · {draft.versions.length} 个版本</summary>
        {draft.versions.map(v=><div key={v.revision} className="row"><small>{v.created} UTC · {v.revision.slice(0,8)}</small>
          {v.revision===draft.current?<small>当前版本</small>:<button disabled={!!busy} onClick={()=>void review(v)}>预览此版本</button>}</div>)}
      </details>}
      {(!settings.cloud||(draft.existing&&!settings.gallery))&&(editable?<button disabled={!!busy} onClick={()=>{reset();configure(true)}}>设置发布连接</button>:
        <p>请在服务端配置发布环境变量。</p>)}
      {!remove&&!draft.existing&&<small>{changing?"此操作将覆盖当前线上作品。":""}任何获得链接的人都能查看网页和其中的资源。</small>}
      <div className="row"><button disabled={!!busy} onClick={reset}>返回</button>
        <button className="solid" disabled={!settings.cloud||(listing&&!settings.gallery)||!!busy} onClick={()=>void perform(draft.existing?"正在核验并提交收录…":remove?"正在提交…":"正在发布并验证首页…", async()=>{
          ticket.current=""
          try{
            const value=await api<Receipt>(root+draft.ticket+"/confirm",{revision,listing,original,remove})
            finish(value);done({...value,title:draft.title,slug:draft.slug})
          }
          catch(e){reset();throw e}
        })}>{scope}</button></div>
    </section>:null}
    {!config&&settings?.temporary&&<small>系统凭据库不可用，本次连接仅在当前进程有效。</small>}
    {busy&&<p role="status">{busy}</p>}
    {error&&<p role="alert">{error}</p>}
  </dialog>
}

export function Publish({file,done}:{file:Asset;done:Done}){
  const [show,set]=useState(false)
  return <>
    <button className="pub-open" title="发布作品" aria-label={"发布 "+file.name} onClick={()=>set(true)}><CloudUpload/>发布</button>
    {show&&createPortal(<PublishDialog file={file} done={done} close={()=>set(false)}/>,document.body)}
  </>
}

function statusText(value:Receipt){
  if(value.automatic&&value.status==="pending")return "已提交收录 PR，CI 通过后自动合并"
  if(value.automatic&&value.status==="merged")return "收录 PR 已合并，正在验证作品展页面"
  return messages[value.status]
}

function useReceipt(run:string,initial?:Receipt){
  const [latest,update]=useState<Receipt>()
  const value=initial?.pr&&initial.pr===latest?.pr&&initial.revision===latest.revision?latest:initial
  useEffect(()=>{
    if(!value?.automatic||!["pending","merged"].includes(value.status))return
    let active=true
    const timer=setInterval(()=>{
      api<Receipt>(root+"receipts/"+run).then(next=>{
        if(active&&value.pr===next.pr&&value.revision===next.revision)update(next)
      }).catch(()=>{})
    },8000)
    return ()=>{active=false;clearInterval(timer)}
  },[run,value?.automatic,value?.pr,value?.revision,value?.status])
  return value
}

export function PublicationCard({run,value,auto,done}:{run:Run;value?:Receipt;auto?:boolean;done:Done}){
  const intent=run.publication
  const [show,open]=useState(Boolean(auto&&intent&&!value))
  const receipt=useReceipt(run.run_id,value)
  if(!intent&&!receipt)return null
  const title=receipt?.title||intent?.title
  const file={run:run.run_id,id:intent?.artifact||"",name:intent?.title||""}
  return <div className="publication-card">
    <div className="publication-heading"><CloudUpload size={20}/>
      <strong>{title}</strong>
      {intent&&(!receipt||["listing_failed","unverified","blocked","ci_failed","expired"].includes(receipt.status))&&
        <button className="accent" onClick={()=>open(true)}>{intent.existing?"检查收录":"检查发布"}</button>}
    </div>
    {receipt?<>
      <span role="status">{statusText(receipt)}</span>
      <a href={receipt.url} target="_blank" rel="noreferrer">{receipt.url} <ExternalLink size={14}/></a>
      <div className="row">
        {receipt.pr&&<a href={receipt.pr} target="_blank" rel="noreferrer">查看 GitHub PR ↗</a>}
        {receipt.detail&&<a href={receipt.detail} target="_blank" rel="noreferrer">打开作品展 ↗</a>}
      </div>
    </>:<small>{intent?.existing?"等待确认 · 仅将线上版本收录到作品展":"等待确认 · 尚未上传到 Cloudflare"}</small>}
    {show&&intent&&createPortal(<PublishDialog file={file} intent={intent} done={done} close={()=>open(false)}/>,document.body)}
  </div>
}
