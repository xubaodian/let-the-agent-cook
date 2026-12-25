import {useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode} from "react"
import {Check, ChevronDown, Search} from "lucide-react"
import "./select.css"

type Option={value:string;label:string}
type Props={label:string;options:Option[];value:string;choose:(id:string)=>void}
export const modelOptions=(ids:string[])=>ids.map(value=>({value,label:value}))

export function OptionList({label,options,value,choose,close,loading}:Props&{close:()=>void;loading?:boolean}){
  const id=useId()
  const hint=label==="按项目筛选"?"搜索项目":"搜索"+label
  const field=useRef<HTMLInputElement>(null)
  const list=useRef<HTMLDivElement>(null)
  const [query,filter]=useState("")
  const [index,highlight]=useState(()=>Math.max(0,options.findIndex(o=>o.value===value)))
  const rows=options.filter(o=>o.label.toLowerCase().includes(query.trim().toLowerCase()))
  const active=Math.min(index,rows.length-1)
  useLayoutEffect(()=>{field.current?.focus()},[])
  useEffect(()=>{list.current?.children[active]?.scrollIntoView({block:"nearest"})},[active,query])
  return <div className="option-list">
    <div className="option-search"><Search/>
      <input ref={field} role="combobox" aria-expanded="true" aria-controls={id} aria-label={hint}
        aria-activedescendant={active>=0?id+"-"+active:undefined} placeholder={hint} value={query}
        onChange={e=>{filter(e.target.value);highlight(0)}} onKeyDown={e=>{
          if(e.nativeEvent.isComposing)return
          if(!["Enter","Escape","ArrowDown","ArrowUp"].includes(e.key))return
          e.preventDefault();e.stopPropagation()
          if(e.key==="Escape")close()
          else if(e.key==="Enter"){if(rows[active])choose(rows[active].value)}
          else highlight(Math.max(0,Math.min(rows.length-1,active+(e.key==="ArrowDown"?1:-1))))
        }}/></div>
    <div role="listbox" id={id} ref={list} aria-label={label+"列表"}>
      {rows.map((o,i)=><button type="button" role="option" tabIndex={-1} aria-selected={o.value===value}
        key={o.value} id={id+"-"+i} className={active===i?"chosen":""}
        onMouseDown={e=>e.preventDefault()} onClick={()=>choose(o.value)}>
        {o.label}{value===o.value&&<Check/>}</button>)}
    </div>
    {!rows.length&&<small role="status">{loading?"正在获取列表…":query?"没有匹配项，试试其他关键词":"暂无可选项"}</small>}
  </div>
}

// A native popover stays above scrollable dialogs and dismisses on outside click.
export function SearchSelect({label,value,options,choose,disabled,icon,action}:Props&{
  disabled?:boolean;icon?:ReactNode;action?:{label:string;open:()=>void}
}){
  const [open,setOpen]=useState(false)
  const trigger=useRef<HTMLButtonElement>(null)
  const popup=useRef<HTMLDivElement>(null)
  const id=useId()
  const title=options.find(o=>o.value===value)?.label||value||"请选择"
  function close(){
    popup.current?.hidePopover()
    trigger.current?.focus({preventScroll:true})
  }
  useLayoutEffect(()=>{
    const panel=popup.current!,button=trigger.current!
    const toggle=()=>setOpen(panel.matches(":popover-open"))
    function place(){
      const r=button.getBoundingClientRect()
      const width=Math.min(innerWidth-24,Math.max(288,r.width))
      const above=r.top>innerHeight-r.bottom && innerHeight-r.bottom<320
      Object.assign(panel.style,{width:width+"px",left:Math.max(12,Math.min(innerWidth-width-12,r.left))+"px",
        top:above?"auto":r.bottom+6+"px",bottom:above?innerHeight-r.top+6+"px":"auto",
        maxHeight:Math.max(120,(above?r.top:innerHeight-r.bottom)-18)+"px"})
    }
    panel.addEventListener("toggle",toggle)
    const before=(e:Event)=>{if((e as ToggleEvent).newState==="open")place()}
    panel.addEventListener("beforetoggle",before)
    if(open){
      window.addEventListener("resize",place)
      document.addEventListener("scroll",place,true)
    }
    return ()=>{
      panel.removeEventListener("toggle",toggle)
      panel.removeEventListener("beforetoggle",before)
      window.removeEventListener("resize",place)
      document.removeEventListener("scroll",place,true)
    }
  },[open])
  return <div className="search-select">
    <button type="button" className="select-trigger" ref={trigger} disabled={disabled} title={label+" · "+title}
      aria-label={label} aria-expanded={open} aria-haspopup="listbox" aria-controls={id} popoverTarget={id}
      onKeyDown={e=>{if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();popup.current?.showPopover()}}}>
      {icon}<span>{title}</span><ChevronDown/>
    </button>
    <div id={id} ref={popup} popover="auto" className="select-popover"
      onBlur={e=>{if(e.relatedTarget!==trigger.current&&!e.currentTarget.contains(e.relatedTarget)&&e.currentTarget.matches(":popover-open"))e.currentTarget.hidePopover()}}>
      {open&&<OptionList label={label} value={value} options={options} close={close}
        choose={v=>{close();choose(v)}}/>}
      {open&&action&&<button className="select-action" type="button" onClick={()=>{close();action.open()}}>
        {action.label}
      </button>}
    </div>
  </div>
}
