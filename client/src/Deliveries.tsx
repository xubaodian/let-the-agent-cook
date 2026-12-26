import {Publish,type Receipt} from "./Publish"
import {useState} from "react"
import {Download, File, FileArchive, FileAudio, FileCode2, FileText, FileType, FileVideo, Image, LoaderCircle, Presentation, Sheet} from "lucide-react"
import {api, type Asset, request} from "./api"

export function address(a:Asset){return "runs/"+a.run+"/artifacts/"+a.id}

const kinds=[
  {pattern:/^(pptx?|odp|key)$|presentation|powerpoint/,label:"演示文稿",Icon:Presentation,tone:"orange"},
  {pattern:/^(xlsx?|ods|csv|tsv|numbers)$|spreadsheet|excel/,label:"表格",Icon:Sheet,tone:"green"},
  {pattern:/^pdf$|application\/pdf/,label:"PDF",Icon:FileType,tone:"red"},
  {pattern:/^(docx?|odt|rtf|pages)$|wordprocessing|msword/,label:"文档",Icon:FileText,tone:"blue"},
  {pattern:/^(md|mdx|markdown)$|text\/markdown/,label:"Markdown",Icon:FileText,tone:"slate"},
  {pattern:/^(png|jpe?g|gif|webp|svg|avif|heic)$|^image\//,label:"图片",Icon:Image,tone:"purple"},
  {pattern:/^(mp4|mov|webm|mkv)$|^video\//,label:"视频",Icon:FileVideo,tone:"purple"},
  {pattern:/^(mp3|wav|ogg|m4a)$|^audio\//,label:"音频",Icon:FileAudio,tone:"purple"},
  {pattern:/^(zip|tar|gz|7z|rar)$|application\/(zip|gzip)/,label:"压缩包",Icon:FileArchive,tone:"orange"},
  {pattern:/^html?$|text\/html/,label:"网页",Icon:FileCode2,tone:"blue"},
  {pattern:/^(css|[jt]sx?|json|py|sql|xml|ya?ml|sh|go|rs)$/,label:"代码",Icon:FileCode2,tone:"slate"},
  {pattern:/^txt$|^text\//,label:"文本",Icon:FileText,tone:"slate"},
]
function kind(file:Asset){
  if(file.name.toLowerCase().endsWith(".publish.zip"))return {label:"网页作品包",Icon:FileCode2,tone:"blue"}
  const ext=file.name.split(".").pop()!.toLowerCase()
  return kinds.find(k=>k.pattern.test(ext))??kinds.find(k=>k.pattern.test(file.media_type))??
    {label:"文件",Icon:File,tone:"slate"}
}

export function DownloadButton({file,fail}:{file:Asset;fail:(error:string)=>void}){
  const [busy,setBusy]=useState(false)
  async function download(){
    setBusy(true);fail("")
    try{
      const data=await (await request(address(file))).blob()
      const a=document.createElement("a")
      a.href=URL.createObjectURL(data)
      a.download=file.name.split("/").pop()!
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    }catch{fail("下载失败，请点击下载按钮重试。")}
    finally{setBusy(false)}
  }
  return <button className="download" title="下载原件" aria-label={"下载 "+file.name} disabled={busy} onClick={download}>
    {busy?<LoaderCircle className="spin"/>:<Download/>}
  </button>
}

export function Delivery({file,open,done,recovered}:{file:Asset;open:(a:Asset)=>void;done:(receipt:Receipt)=>void;recovered?:boolean}){
  const {Icon,label,tone}=kind(file)
  const [error,fail]=useState("")
  return <div className="delivery">
    <button className="file-info" title={file.name} aria-label={"预览 "+file.name} onClick={()=>open(file)}>
      <span className={"file-icon "+tone}><Icon/></span>
      <span className="file-meta"><b>{file.name}</b><small>{label} · v{file.version}</small></span>
    </button>
    {!recovered&&/\.(publish\.zip|html?|pptx)$/i.test(file.name)&&<Publish file={file} done={done}/>}
    <DownloadButton file={file} fail={fail}/>
    {!recovered&&window.cook&&file.name.endsWith(".skill.zip")&&<button onClick={async()=>{
      try{
        const blob=await (await request(address(file))).blob()
        if(blob.size>16*1024*1024)throw Error("草稿过大")
        const reader=new FileReader()
        reader.onload=()=>api("extensions/install?draft=true",{zip:String(reader.result).split(",")[1]})
          .then(()=>fail("草稿已保存，请到插件的技能页比较并审批。")).catch(e=>fail(String(e)))
        reader.readAsDataURL(blob)
      }catch(e){fail(String(e))}
    }}>提交技能草稿</button>}
    {error&&<small role="alert">{error}</small>}
  </div>
}
