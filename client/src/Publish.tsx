import {useEffect, useRef, useState} from "react"
import {createPortal} from "react-dom"
import {Check, CloudUpload, Copy, ExternalLink, Settings2, X} from "lucide-react"
import {api, type Asset} from "./api"
import "./publish.css"

type Settings={account:string;repo:string;cloud:boolean;gallery:boolean;editable:boolean;temporary:boolean}
type Version={revision:string;title:string;created:string;original:number}
type Draft={
  slug:string;title:string;summary:string;kind:"website"|"game"|"slides";ticket:string;cover:string;
  revision:string;withOriginal:string|null;omittedOriginal?:boolean;files:{name:string;bytes:number}[];versions:Version[];current:string|null;url:string|null
}
type Receipt={status:keyof typeof messages;url:string;revision:string;pr?:string;detail?:string;error?:string}
const messages={
  published:"作品已上线，已验证首页",pending:"作品展变更已提交，等待合并",
  listed:"作品展已收录，已验证详情页",merged:"目录已合并，请检查主站部署",absent:"作品不在主站目录中",
  listing_failed:"作品已上线，收录请求未完成",unverified:"已上传，尚未验证首页，请稍后重试"
}
const root="publications/"
function PublishDialog({file,close}:{file:Asset;close:()=>void}){
  const modal=useRef<HTMLDialogElement>(null)
  const ticket=useRef("")
  const [settings,setSettings]=useState<Settings>()
  const [config,configure]=useState(false)
  const [busy,wait]=useState("")
  const [error,fail]=useState("")
  const [draft,preview]=useState<Draft>()
  const [receipt,finish]=useState<Receipt>()
  const [copied,copy]=useState(false)
  const [original,include]=useState(false)
  const [listing,list]=useState(false)
  const [remove,unlist]=useState(false)
  const [version,restore]=useState("")
  const [slug,setSlug]=useState("")
  const [title,setTitle]=useState(file.name.split("/").pop()!.replace(/\.[^.]+$/,"").slice(0,100))
  const [summary,setSummary]=useState("")
  const [game,setGame]=useState(false)
  const bundle=file.name.endsWith(".publish.zip")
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
    api<Settings>(root+"settings").then(setSettings)
      .catch(()=>fail("连接发布服务失败，请检查服务版本。"))
    return ()=>{release();el.close()}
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
        run:file.run,artifact:file.id,...(!bundle?{slug,title,summary,game}:{}),
        ...(historical?{version:historical.revision,slug:draft?.slug}:{})
      })
      if(!modal.current){void api(root+data.ticket,{},"DELETE").catch(()=>{});return}
      ticket.current=data.ticket
      preview(data);restore(historical?.revision||"");unlist(false);include(Boolean(historical?.original&&data.withOriginal));list(false)
    })
  }
  const revision=original?draft?.withOriginal:draft?.revision
  const changing=!!draft?.current&&draft.current!==revision
  const scope=remove?"提交下架 PR":version?"确认回滚并公开":changing?"确认更新公开版本":"确认公开发布"
  return <dialog ref={modal} className="publish" aria-label="发布作品" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
    <header><CloudUpload/><b>发布作品</b>
      {editable&&!config&&!receipt&&<button disabled={!!busy} aria-label="发布连接" onClick={()=>{reset();configure(true)}}><Settings2/></button>}
      <button disabled={!!busy} aria-label="关闭发布" onClick={close}><X/></button>
    </header>
    {settings&&config&&editable?<form onSubmit={e=>{
      e.preventDefault()
      const fields=new FormData(e.currentTarget)
      void perform("正在保存…",async()=>{
        const saved=await api<Settings>(root+"settings",{account:fields.get("account"),repo:fields.get("repo"),
          token:fields.get("token")||null,github:fields.get("github")||null},"PUT")
        setSettings(saved);configure(false)
      })
    }}>
      <strong>Cloudflare Workers</strong>
      <label>Account ID<input name="account" required pattern="[0-9a-fA-F]{32}" defaultValue={settings.account}/></label>
      <label>Workers 编辑令牌<input name="token" autoComplete="off" type="password" required={!settings.cloud} placeholder={settings.cloud?"留空保留当前令牌":"仅授权目标账号"}/></label>
      <strong>作品展 · 可选</strong>
      <label>GitHub 仓库<input name="repo" defaultValue={settings.repo} placeholder="owner/repository"/></label>
      <label>仓库发布令牌<input autoComplete="off" type="password" name="github" placeholder={settings.gallery?"留空保留当前令牌":"仅授权内容和 PR 读写"}/></label>
      <small>凭据优先保存在系统凭据库，仅由本机发布服务使用。更换账号或仓库时请重新填写对应令牌。</small>
      <div className="row">
        <button type="button" disabled={!!busy} onClick={()=>configure(false)}>返回</button>
        {settings.cloud&&<button type="button" disabled={!!busy} onClick={()=>void perform("正在断开…",async()=>{
          setSettings(await api<Settings>(root+"settings",{},"DELETE"));configure(false)
        })}>断开发布连接</button>}
        <button className="solid" disabled={!!busy}>保存连接</button>
      </div>
    </form>:receipt?<section>
      <h3>{messages[receipt.status]}</h3>
      <div className="pub-link"><a target="_blank" rel="noreferrer" href={receipt.url}>{receipt.url}</a>
        <button aria-label="复制作品链接" onClick={()=>navigator.clipboard.writeText(receipt.url).then(()=>copy(true)).catch(()=>fail("请手动复制链接。"))}>{copied?<Check/>:<Copy/>}</button>
      </div>
      {receipt.pr&&<a href={receipt.pr} target="_blank" rel="noreferrer">查看 GitHub PR <ExternalLink/></a>}
      {receipt.detail&&<a href={receipt.detail} target="_blank" rel="noreferrer">打开作品展详情 <ExternalLink/></a>}
      <small>版本 {receipt.revision?.slice(0,12)}</small>
      {receipt.error&&<p>{receipt.error}</p>}
      {remove&&<p>此操作仅移除展览条目，作品网址仍然可用。</p>}
      <button className="accent" onClick={reset}>返回发布与版本管理</button>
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
      <small>Cloudflare · {settings.account||"未连接"} · {draft.slug}</small>
      {draft.url&&<a href={draft.url} target="_blank" rel="noreferrer">当前作品 {draft.url}</a>}
      <details><summary>公开文件 · {draft.files.length+(original?1:0)} 项</summary>
        <ul>{draft.files.map(f=><li key={f.name}>{f.name} · {Math.ceil(f.bytes/1024)} KB</li>)}{original&&<li>slides.pptx · 原始文稿</li>}</ul>
      </details>
      {draft.omittedOriginal&&<small>原件和预览合计超过限制，本次只可发布渲染后的页面。</small>}
      {draft.withOriginal&&<label><input type="checkbox" checked={original} disabled={remove} onChange={e=>include(e.target.checked)}/>公开原始 PPTX（请检查隐藏页、备注和嵌入数据）</label>}
      {settings.gallery?<label><input type="checkbox" disabled={remove} checked={listing} onChange={e=>list(e.target.checked)}/>收录到作品展 · {settings.repo}</label>:
        <small>配置 GitHub 发布连接后可提交作品展收录。</small>}
      {listing&&<small>将向仓库提交含封面、标题、简介和链接的 PR，公开仓库的 PR 也公开可见。</small>}
      {settings.gallery&&draft.current===revision&&!listing&&<label><input type="checkbox" checked={remove} onChange={e=>unlist(e.target.checked)}/>仅从 {settings.repo} 下架，保留网址</label>}
      {!!draft.versions.length&&<details><summary>发布历史 · {draft.versions.length} 个版本</summary>
        {draft.versions.map(v=><div key={v.revision} className="row"><small>{v.created} UTC · {v.revision.slice(0,8)}</small>
          {v.revision===draft.current?<small>当前版本</small>:<button disabled={!!busy} onClick={()=>void review(v)}>预览此版本</button>}</div>)}
      </details>}
      {!settings.cloud&&(editable?<button disabled={!!busy} onClick={()=>{reset();configure(true)}}>设置发布连接</button>:
        <p>请在服务端配置发布环境变量。</p>)}
      {!remove&&<small>{changing?"此操作将覆盖当前线上作品。":""}任何获得链接的人都能查看网页和其中的资源。</small>}
      <div className="row"><button disabled={!!busy} onClick={reset}>返回</button>
        <button className="solid" disabled={!settings.cloud||!!busy} onClick={()=>void perform(remove?"正在提交…":"正在发布并验证首页…", async()=>{
          ticket.current=""
          try{finish(await api<Receipt>(root+draft.ticket+"/confirm",{revision,listing,original,remove}))}
          catch(e){reset();throw e}
        })}>{scope}</button></div>
    </section>:null}
    {settings?.temporary&&<small>系统凭据库不可用，本次连接仅在当前进程有效。</small>}
    {busy&&<p role="status">{busy}</p>}
    {error&&<p role="alert">{error}</p>}
  </dialog>
}

export function Publish({file}:{file:Asset}){
  const [show,set]=useState(false)
  return <>
    <button className="pub-open" title="发布作品" aria-label={"发布 "+file.name} onClick={()=>set(true)}><CloudUpload/>发布</button>
    {show&&createPortal(<PublishDialog file={file} close={()=>set(false)}/>,document.body)}
  </>
}
