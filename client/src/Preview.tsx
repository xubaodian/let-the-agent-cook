import {useEffect, useState} from "react"
import {address, DownloadButton} from "./Deliveries"
import {X, AtSign, FilePenLine, Play, LoaderCircle, Box} from "lucide-react"
import Markdown from "react-markdown"
import gfm from "remark-gfm"
import {diffLines} from "diff"
import {type Asset, request} from "./api"

export function Message({text}:{text:string}) {
  return <div className="markdown"><Markdown remarkPlugins={[gfm]} skipHtml components={{
    img:({alt})=><em>{alt || "图片"}</em>,
    a:({href,children})=>href?.startsWith("https://") ?
      <a target="_blank" rel="noreferrer" href={href}>{children}</a> : <span>{children}</span>
  }}>{text}</Markdown></div>
}

const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data: blob:; media-src data: blob:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
type Content = {url:string; type:string; text?:string; old?:string}
type Props = {file:Asset; files:Asset[]; change:(a:Asset|null)=>void; attach:(a:Asset, f:File,page:string)=>void}

export function Preview({file,files,change,attach}:Props) {
  const related = files.filter(f=>f.name===file.name)
  const previous = related[file.version-2]
  const [content,set] = useState<Content>()
  const [error,fail] = useState("")
  const [downloadError,downloadFail]=useState("")
  const [opening,setOpening]=useState(false)
  const packaged=file.name.toLowerCase().endsWith(".publish.zip")
  const interactive=!!window.cook&&(packaged||/\.html?$/i.test(file.name))
  async function play(){
    setOpening(true);downloadFail("")
    try{await window.cook!.call({action:"webPreview",run:file.run,artifact:file.id})}
    catch(e){downloadFail(String(e).split("Error: ").pop()||"无法打开预览。")}
    finally{setOpening(false)}
  }
  const launch=<button className="solid" onClick={play} disabled={opening}>
    {opening?<LoaderCircle className="spin"/>:<Play/>}{opening?"正在加载…":"交互预览"}
  </button>
  const [mode,view] = useState("预览")
  const [text,edit] = useState("")
  const [page,locate] = useState("")
  const ext = file.name.split(".").pop()?.toLowerCase() || ""
  const office = ["pptx","docx","xlsx","odp","odt","ods"].includes(ext)
  const editable = /^(txt|md|csv|html?|css|js|ts|jsx|tsx|json|xml|py|sql|yml|yaml|log|sh|rs|go|svg)$/.test(ext)
  useEffect(()=>{
    const stop = new AbortController()
    let url = ""
    async function read() {
      const r=await request(address(file)+(office?"/preview":""),{signal:stop.signal})
      const blob=await r.blob()
      const type=blob.type.split(";")[0]
      const source=editable && blob.size<=1024*1024 ? await blob.text():undefined
      const old=source!==undefined && previous ? await (await request(address(previous),{signal:stop.signal})).text():undefined
      if(stop.signal.aborted) return
      url=URL.createObjectURL(blob)
      edit(source||"")
      set({url,type,text:source,old})
    }
    if(packaged)return
    read().catch(e=>{if(!stop.signal.aborted)fail(e.message)})
    return ()=>{stop.abort();if(url)URL.revokeObjectURL(url)}
  },[file.id,file.run])

  async function reference() {
    try {
      const data=content?.text!==undefined ? text : await (await request(address(file))).blob()
      const f=new File([data],file.name.split("/").pop()!)
      Object.defineProperty(f,"webkitRelativePath",{value:file.name})
      attach(file,f,page)
    }catch(e){fail(String(e))}
  }
  function body(c:Content) {
    if(c.type==="application/pdf") return <iframe title="PDF" src={c.url+(page?"#page="+page:"")}/>
    if(c.type.startsWith("image/") && ext!=="svg") return <img alt={file.name} src={c.url}/>
    if(c.type.startsWith("video/")) return <video controls src={c.url}/>
    if(c.type.startsWith("audio/")) return <audio controls src={c.url}/>
    if(c.text===undefined) return <p className="hint">请下载原件查看大文件或此格式的内容。</p>
    if(mode==="编辑") return <textarea className="editor" spellCheck={false} value={text} onChange={e=>edit(e.target.value)}/>
    if(mode==="对比") return <pre>{diffLines(text!==c.text?c.text:c.old||"",text,{maxEditLength:2000})?.map((s,i)=>
      <span key={i} className={s.added?"added":s.removed?"removed":""}>{s.value}</span>) ?? "差异过大，请下载原件。"}</pre>
    if(ext==="md") return <Message text={text}/>
    if(["htm","html"].includes(ext)) return <iframe sandbox="" title="静态预览" srcDoc={policy+text}/>
    return <pre>{text}</pre>
  }
  return <aside className="preview">
    <header><FilePenLine size={17}/><b>{file.name}</b>
      <select aria-label="版本" value={file.version} onChange={e=>change(related[Number(e.target.value)-1])}>
        {related.map(a=><option key={a.version} value={a.version}>v{a.version}</option>)}</select>
      <DownloadButton file={file} fail={downloadFail}/>
      <button title="关闭预览" onClick={()=>change(null)}><X/></button>
    </header>
    <div className="row tabs">
      {content?.text!==undefined && ["预览","编辑",...(previous||text!==content.text?["对比"]:[])].map(m=>
        <button key={m} className={mode===m?"chosen":""} onClick={()=>view(m)}>{m}</button>)}
      {interactive&&!packaged&&mode==="预览"&&(content?.text===undefined||text===content.text)&&launch}
      {(office||ext==="pdf") && <input type="number" aria-label="页码" min="1" placeholder="页码" value={page} onChange={e=>locate(e.target.value)}/>}
      <button className="accent" onClick={reference}><AtSign/>{content?.text!==undefined && text!==content.text?"附上修改稿":"引用此版本"}</button>
    </div>
    {downloadError&&<p role="alert">{downloadError}</p>}
    {error && <p role="alert">{error}</p>}
    <div className="sheet">{packaged?
      <div className="site-draft">
        <Box size={32}/><b>网页作品包</b>
        {interactive?<><p>在独立窗口里操作网页，仅读取包内资源。预览不会上传或公开作品。</p>{launch}</>:
          <p>用本地桌面端交互预览，或下载后通过本地静态服务器打开 site 目录。</p>}
      </div>
      :content?body(content):!error&&<p className="hint">正在准备预览…</p>}</div>
  </aside>
}
