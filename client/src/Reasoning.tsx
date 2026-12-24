import {BrainCircuit} from "lucide-react"

export type Efforts=Record<string,string>
export type Support=Record<string,string[]>
export type Reasoning={defaults:Efforts;supported:Support;provider?:string;labels?:Record<string,string>}
const levels=["low","medium","high","xhigh"]
export const effortLabels:Record<string,string>={default:"模型默认",low:"Low",medium:"Medium",high:"High",xhigh:"XHigh"}

export function effortOptions(model:string,supported:Support,desired?:string){
  const known=Object.hasOwn(supported,model)
  const options=known?levels.filter(id=>supported[model].includes(id)):levels
  const value=desired&&options.includes(desired)?desired:"default"
  const stale=!!desired&&desired!==value
  const hint=stale?"已选档位不再可用，本次使用模型默认。":
    !options.length?"此模型未提供可选的推理档位。":
    !known?"尚未核实可用档位，手动选择前请确认模型支持。":
    "仅显示此模型支持的档位。较高档位可能增加耗时和费用。"
  return {options:["default",...options],value,hint,stale}
}

type Props={selection:ReturnType<typeof effortOptions>;choose:(level:string)=>void;disabled?:boolean}
export function DefaultEffort({selection,choose}:Props){
  const {value,options,hint,stale}=selection
  return <div className="default-effort">
    <div className="row"><strong>默认推理档位</strong><small>按对话模型保存</small></div>
    <div role="group" aria-label="默认推理档位">
      {options.map(id=><button type="button" key={id} aria-pressed={id===value} onClick={()=>choose(id)}
        disabled={options.length===1&&!stale}>{effortLabels[id]}</button>)}
    </div>
    <small>{hint}</small>
  </div>
}

export function TurnEffort({selection,choose,disabled}:Props){
  const {value,options,hint}=selection
  return <div className="effort-control" title={"推理档位 · "+effortLabels[value]+"　"+hint}>
    <BrainCircuit aria-hidden="true"/>
    <select aria-label="推理档位" value={value} disabled={disabled||options.length===1}
      onChange={e=>choose(e.target.value)}>
      {options.map(id=><option key={id} value={id}>{id==="default"?"默认":effortLabels[id]}</option>)}
    </select>
  </div>
}
