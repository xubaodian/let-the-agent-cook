import {useState} from "react"
import {ArrowLeft,BookOpen,CalendarClock,Check,ChevronRight,FolderPlus,MessageSquare,Plug,Puzzle,Workflow} from "lucide-react"
import {type Features,type Models,type Project} from "./api"
import {Automations} from "./Automations"
import {Extensions,type Selection} from "./Extensions"
import {Memories} from "./Memories"
import {Workflows} from "./Workflows"
import "./guide.css"

const paths={
  chat:{icon:MessageSquare,name:"发起第一次对话",hint:"用一段会议记录试试摘要",step:"编辑示例，把它放入输入框。确认模型后，点击发送才会使用模型额度。"},
  project:{icon:FolderPlus,name:"创建项目",hint:"把指令、资料和对话放在一起",step:"为项目命名，写下希望助理每次都遵循的要求。保存后就能在项目首页添加目标和文件。"},
  memory:{icon:BookOpen,name:"添加记忆",hint:"让助理记住你的偏好",step:"写一条偏好，例如“周报先写结论，再列数据来源”。选择适用项目再保存。请勿填写密钥等敏感信息。"},
  plugins:{icon:Puzzle,name:"启用 Plugin",hint:"选择插件，补齐所需的技能",step:"选择内置或已导入的插件，核对依赖和生效范围，再保存选择。插件自带的 MCP 工具需要单独授权。"},
  mcp_tools:{icon:Plug,name:"接入 MCP",hint:"添加服务并按需授权工具",step:"选择已有服务或添加 MCP，核对连接目标并测试。只勾选需要的工具，再保存到选定范围。"},
  workflows:{icon:Workflow,name:"创建工作流",hint:"将重复工作拆成可复用步骤",step:"编辑示例并生成草稿，或手动编写。核对每步的验收要求并保存。保存不会运行工作流。"},
  schedules:{icon:CalendarClock,name:"创建定时任务",hint:"设置执行时间，定期收到结果",step:"检查任务、时间和时区。示例默认停用，勾选启用并保存后才会自动运行。"}
}
type Path=keyof typeof paths
type Props={
  models:Models;features:Features;projects:Project[];project:string;session:string
  draft?:Selection;setDraft:(s?:Selection)=>void;visit:(id:string)=>Promise<void>
  close:()=>void;compose:(text:string)=>void;create:(data:FormData)=>Promise<void>;running:boolean
}
const sample="把下面的会议记录整理成结论和行动清单，标明负责人、截止时间和待确认事项。\n\n周一例会决定下周五上线新版。小林周三前完成测试，小陈负责发布说明，培训时间待定。"

export function Guide({models,features,projects,project,session,draft,setDraft,visit,close,compose,create,running}:Props){
  const [path,pick]=useState<Path>()
  const [done,finish]=useState(false)
  const [task,write]=useState(sample)
  const [busy,lock]=useState(false)
  const enabled:Record<Path,boolean>={chat:true,project:!!features.projects,plugins:!!features.extensions,
    mcp_tools:!!features.extensions,memory:!!features.memory,workflows:!!features.workflows,schedules:true}
  const saved=()=>{finish(true);document.querySelector("dialog")?.scrollTo(0,0)}
  if(!path)return <div className="guide">
    <div className="guide-intro">
      <small><Check/>已连接 · {models.chat.default}</small>
      <h2>想先试试什么？</h2><p>任选一项，跟着提示完成。以后可从侧栏再次打开。</p>
    </div>
    <div className="guide-grid">{(Object.keys(paths) as Path[]).filter(k=>enabled[k]).map(k=>{
      const {icon:Icon,name,hint}=paths[k]
      return <button key={k} type="button" disabled={running&&(k==="chat"||k==="project")} onClick={()=>pick(k)}>
        <Icon/><span><strong>{name}</strong><small>{hint}</small></span><ChevronRight/></button>
    })}</div>
    {running&&<p>当前任务结束后可体验对话和项目创建。</p>}
    <button className="guide-skip" onClick={close}>跳过引导，返回工作台</button>
  </div>
  const item=paths[path]
  const back=()=>{pick(undefined);finish(false)}
  return <div className="guide">
    <div className="row"><button disabled={busy} onClick={back}><ArrowLeft/>选择其他功能</button><small>{done?"已完成":"正在体验"} · {item.name}</small></div>
    {done?<div className="guide-intro">
      <small><Check/>保存成功</small><h2>{item.name}已完成</h2>
      <p>{path==="memory"?"可在侧栏的记忆中心查看来源、修改偏好或恢复旧版本。":
        path==="workflows"?"打开侧栏工作流，填写参数后即可手动运行或定时执行。":
        path==="schedules"?"在定时任务中查看启用状态，执行结果会出现在收件箱。":
        "下次任务会使用刚才保存的配置。可随时去扩展中心调整范围和权限。"}</p>
      <button className="solid" onClick={close}>完成引导</button>
    </div>:<>
      <p className="guide-hint">{item.step}</p>
      {path==="chat"&&<>
        <label>任务草稿<textarea autoFocus value={task} onChange={e=>write(e.target.value)}/></label>
        <div className="row"><button onClick={()=>write(sample)}>恢复示例</button>
          <button className="solid" disabled={!task.trim()||running} onClick={()=>compose(task.trim())}>放入输入框<ChevronRight/></button></div>
      </>}
      {path==="project"&&<form onSubmit={async e=>{
        e.preventDefault();lock(true)
        try{await create(new FormData(e.currentTarget))}finally{lock(false)}
      }}>
        <label>项目名称<input autoFocus name="name" required maxLength={160} placeholder="例如，产品周报"/></label>
        <label>项目指令<textarea name="instructions" maxLength={12000} defaultValue="先总结本周进展，再列出风险和下周计划。缺失的数据标记为待补充。"/></label>
        <button disabled={busy} className="solid">创建并打开项目</button>
      </form>}
      {path==="memory"&&<Memories projects={projects} guided={saved}/>}
      {(path==="plugins"||path==="mcp_tools")&&<Extensions project={project} session={session}
        draft={draft} setDraft={setDraft} chat={false} initialKind={path} guided={saved}/>}
      {path==="workflows"&&<Workflows project={project} projects={projects} features={features} visit={visit} models={models} guided={saved}/>}
      {path==="schedules"&&<Automations projects={projects} project={project} visit={visit} extensions={features.extensions}
        initial={{enabled:false,project_id:project||null,name:"工作日晨报",task:"整理今天需要跟进的事项，注明优先级和待确认信息。"}} guided={saved}/>}
    </>}
  </div>
}
