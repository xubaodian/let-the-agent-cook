import {useId,useRef,type CSSProperties} from "react"
import {BrainCircuit,RotateCcw} from "lucide-react"

export type Efforts=Record<string,string>
export type Support=Record<string,string[]>
export type Reasoning={defaults:Efforts;supported:Support;provider?:string;labels?:Record<string,string>}
const levels=["none","minimal","low","medium","high","xhigh","max"]
export const effortLabels:Record<string,string>={
  default:"模型默认",none:"关闭",minimal:"极低",low:"低",medium:"中",high:"高",xhigh:"极高",max:"最高"
}

export function effortOptions(model:string,supported:Support,desired?:string){
  const known=Object.hasOwn(supported,model)
  const options=known?levels.filter(id=>supported[model].includes(id)):
    /^(gpt-|o[1-9])/.test(model)?levels:["low","medium","high","xhigh"]
  const value=desired&&options.includes(desired)?desired:"default"
  const stale=!!desired&&desired!=="default"&&desired!==value
  const hint=stale?"已选档位不再可用，本次使用模型默认。":
    !options.length?"此模型未提供可选的推理档位。":
    !known?"服务未列出支持的档位。请按模型能力选择，不确定时使用默认。":
    "仅显示此模型支持的档位。较高档位可能增加耗时和费用。"
  return {options:["default",...options],value,hint,stale}
}

type Props={selection:ReturnType<typeof effortOptions>;choose:(level:string)=>void;disabled?:boolean;model?:string}

export function DefaultEffort({selection,choose}:Props){
  const {value,options,hint,stale}=selection
  return <div className="default-effort">
    <div className="row"><strong>默认推理档位</strong><small>按对话模型保存</small></div>
    <div role="group" aria-label="默认推理档位">
      {options.map(id=><button type="button" key={id} aria-pressed={id===value} title={id} onClick={()=>choose(id)}
        disabled={options.length===1&&!stale}>{effortLabels[id]}</button>)}
    </div>
    <small>{hint}</small>
  </div>
}

export function TurnEffort({selection,choose,disabled,model}:Props){
  const {value,options,hint}=selection
  const key=useId()
  const button=useRef<HTMLButtonElement>(null)
  const panel=useRef<HTMLDivElement>(null)
  const steps=options.slice(1)
  const index=steps.indexOf(value)
  function place(){
    const rect=button.current!.getBoundingClientRect()
    const width=Math.min(302,innerWidth-24)
    const above=rect.top>innerHeight-rect.bottom
    Object.assign(panel.current!.style,{left:Math.max(12,Math.min(rect.left+(rect.width-width)/2,innerWidth-width-12))+"px",
      width:width+"px",bottom:above?innerHeight-rect.top+6+"px":"auto",top:above?"auto":rect.bottom+6+"px"})
  }
  return <div className="turn-setting">
    <button ref={button} type="button" className="select-trigger" title={hint} aria-label="推理档位"
      disabled={disabled||steps.length===0} aria-haspopup="dialog" popoverTarget={key} onClick={place}>
      <BrainCircuit/>{value==="default"?"默认":effortLabels[value]}
    </button>
    <div id={key} ref={panel} popover="auto" role="dialog" aria-label="本次推理" className="effort-popover">
      <div className="effort-heading">
        <b aria-live="polite">{effortLabels[value]}{value!=="default"&&<small> · {value}</small>}</b>
        <small>{model}</small>
        <button type="button" title="恢复模型默认" aria-label="恢复模型默认" onClick={()=>choose("default")}><RotateCcw/></button>
      </div>
      {steps.length>1&&<div className="effort-track" style={{"--progress":(index<0?0:100*index/(steps.length-1))+"%"} as CSSProperties}>
        <div aria-hidden="true">{steps.map(t=><i key={t}/>)}</div>
        <input type="range" aria-label="推理强度" min={0} max={steps.length-1} step={1}
          value={Math.max(index,0)} aria-valuetext={effortLabels[value]} className={index<0?"unselected":""}
          onChange={e=>choose(steps[Number(e.target.value)])}
          onClick={e=>choose(steps[Number(e.currentTarget.value)])}/>
      </div>}
      <div className="effort-notches">{steps.map(id=><button type="button" key={id} aria-pressed={id===value}
        aria-label={id} title={id} onClick={()=>choose(id)}>{effortLabels[id]}</button>)}</div>
      <small>{hint}</small>
    </div>
  </div>
}
