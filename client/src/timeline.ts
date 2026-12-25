import type {Log} from "./api"

export type Tool={name:string; state:"running"|"done"|"failed"; child:boolean}
type Row={seq:number; turn?:number; tokens?:number; text:string; tools:Tool[]; user?:boolean; retry?:boolean}
const key=(event:Log)=>event.run_id+"/"+event.data.tool_call_id

// Keep the stream cursor, never retain tool payloads or raw UI attachments in the transcript.
export function append(history:Log[],batch:Log[]){
  const next=history.slice()
  for(const e of batch){
    const last=next.at(-1)
    if(last&&e.seq<=last.seq)continue
    if(e.type==="context.usage"||e.type==="image.usage"||e.parent_run_id&&e.type==="model.finished"){next.push(e);continue}
    if(e.parent_run_id&&!e.type.startsWith("tool."))continue
    if(e.type==="team.updated"||e.type==="team.message"){
      if(e.type==="team.updated"){
        const prev=next.findIndex(x=>x.type===e.type)
        if(prev>=0)next.splice(prev,1)
      }
      next.push(e);continue
    }
    if(e.type==="message.delta"&&last?.type==="message.delta"&&last.data.turn===e.data.turn){
      next[next.length-1]={...e,data:{turn:e.data.turn,text:(last.data.text||"")+(e.data.text||"")}}
    }else if(["model.started","model.finished","message.delta","tool.started","tool.finished","run.steering","run.submission_required"].includes(e.type)){
      next.push(e)
    }
  }
  return next
}

export function timeline(history:Log[]){
  const rows:Row[]=[]
  const calls=new Map<string,Tool>()
  let row:Row|undefined
  let submitted=false
  let turn:number|undefined
  for(const e of history){
    const {seq,type,data}=e
    if(type.startsWith("team.")||type==="context.usage"||type==="image.usage"||e.parent_run_id&&type==="model.finished")continue
    if(type==="run.steering"){
      rows.push({seq,user:true,text:data.text||"",tools:[]})
      row=undefined
      continue
    }
    if(type==="tool.finished"){
      const tool=calls.get(key(e))
      if(tool){
        tool.state=data.is_error?"failed":"done"
        if(!tool.child&&tool.name==="submit_results"&&!data.is_error)submitted=true
      }
      continue
    }
    if(type==="run.submission_required"){
      submitted=false
      if(row)row.retry=true
      continue
    }
    if(type==="model.started"||!row){
      turn=data.turn??turn
      row={seq,turn,text:"",tools:[]}
      rows.push(row)
    }
    if(type==="model.finished")row.tokens=data.prompt_tokens
    if(type==="message.delta")row.text+=data.text||""
    if(type==="tool.started"){
      const tool:Tool={name:data.name||"工具",state:"running",child:!!e.parent_run_id}
      calls.set(key(e),tool)
      row.tools.push(tool)
    }
  }
  // The last text-only turn belongs to the answer, not to progress.
  const last=row&&!row.tools.length&&!row.retry?rows.pop():undefined
  const rounds=rows.reduce((n,entry)=>entry.user?n:n+1,0)
  let failed=0
  for(const tool of calls.values())if(tool.state==="failed")failed++
  return {rows,answer:last?.text,current:row?.turn,submitted,count:calls.size,rounds,failed}
}
