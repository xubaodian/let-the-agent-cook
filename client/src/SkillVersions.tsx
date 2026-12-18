import {useState,useEffect} from "react"
import {api} from "./api"

type Entry={version:number;id:string;source:string;state:"pending"|"old"|"rejected"|"active"}
type Diff={base:string;id:string;text:string;url:string;entry:Entry}
export function SkillVersions({reload}:{reload:()=>Promise<void>}){
  const [items,set]=useState<Record<string,Entry[]>>({})
  const [error,warn]=useState(""), [view,show]=useState<Diff>(),[locked,lock]=useState(false)
  const refresh=()=>api<Record<string,Entry[]>>("skills/versions").then(set)
  useEffect(()=>{refresh().catch(e=>warn(String(e)))},[])
  async function decide(d:Diff,action:string){
    warn("");lock(true)
    try{
      await api(d.url+"/publish?"+new URLSearchParams({action,ident:d.id,base:d.base}),{})
      show(undefined);await refresh();await reload()
    }catch(e){warn(String(e))}finally{lock(false)}
  }
  if(!Object.keys(items).length&&!error)return null
  return <section>
    <b>Skill 版本与审批</b>
    {error&&<p role="alert">{error}</p>}
    {Object.entries(items).map(([name,versions])=><details key={name} open={versions.some(v=>v.state==="pending")}>
      <summary>{name} · {versions.length} 个版本</summary>
      {versions.map(v=><div key={v.id} className="row ex-item"><span>v{v.version} · {({pending:"待审批",active:"当前版本",old:"历史版本",rejected:"已拒绝"})[v.state]} <small>{v.source}</small></span>
        {["pending","old"].includes(v.state)&&<button onClick={async()=>{
          const url="skills/"+name+"/"+v.version
          try{const data=await api<Diff>(url+"/diff");show({...data,url,entry:v});warn("")}catch(e){warn(String(e))}
        }}>比较 v{v.version}</button>}</div>)}
    </details>)}
    {view&&<>
      <p>与当前版本对比 · {view.url.split("/")[1]} v{view.entry.version}</p>
      <pre style={{maxHeight:260,overflow:"auto",whiteSpace:"pre-wrap"}}>{view.text||"内容相同"}</pre>
      <p>切换影响已选用它的范围。新技能仍需勾选保存。只批准已核对的内容与脚本。</p>
      <div className="row">
        <button onClick={()=>show(undefined)}>关闭对比</button>
        {view.entry.state==="pending"?<>
          <button disabled={locked} onClick={()=>decide(view,"reject")}>拒绝</button>
          <button disabled={locked} className="solid" onClick={()=>decide(view,"approve")}>批准安装</button>
        </>:<button disabled={locked} className="solid" onClick={()=>decide(view,"rollback")}>回滚到此版本</button>}
      </div>
    </>}
  </section>
}
