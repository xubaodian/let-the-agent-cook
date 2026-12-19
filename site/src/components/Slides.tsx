import { useEffect, useRef, useState } from "react"

export default function Slides({ slides }: { slides: { path: string; title: string }[] }) {
  const [index, select] = useState(0)
  const [canExpand, setCanExpand] = useState(false)
  const [full, setFull] = useState(false)
  const viewer = useRef<HTMLDivElement>(null)
  const start = useRef<number | null>(null)
  function move(delta: number) {
    select(i => Math.max(0, Math.min(slides.length - 1, i + delta)))
  }
  useEffect(() => {
    setCanExpand(document.fullscreenEnabled)
    const changed = () => setFull(document.fullscreenElement === viewer.current)
    document.addEventListener("fullscreenchange", changed)
    return () => document.removeEventListener("fullscreenchange", changed)
  }, [])

  return (
    <div ref={viewer} className="slide-viewer" tabIndex={0} role="region" aria-label="幻灯片，左右方向键翻页"
      onKeyDown={e => {
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault()
          move(e.key === "ArrowLeft" ? -1 : 1)
        }
      }}
      onTouchStart={e => {start.current = e.touches.length === 1 ? e.touches[0].clientX : null}}
      onTouchEnd={e => {
        if (start.current === null) return
        const distance = e.changedTouches[0].clientX - start.current
        if (Math.abs(distance) > 55) move(distance > 0 ? -1 : 1)
        start.current = null
      }}>
      <img src={slides[index].path} width="1040" height="585" alt={slides[index].title} loading="lazy" />
      <div className="slide-controls" role="group" aria-label="幻灯片翻页">
        <button type="button" onClick={() => move(-1)} disabled={!index}>上一页</button>
        <span aria-live="polite">{index + 1} / {slides.length}</span>
        <button type="button" onClick={() => move(1)} disabled={index === slides.length - 1}>下一页</button>
        {canExpand && <button type="button" onClick={async () => {
          try {
            if (full) await document.exitFullscreen()
            else await viewer.current?.requestFullscreen()
          } catch {setCanExpand(false)}
        }}>{full ? "退出全屏" : "全屏"}</button>}
      </div>
      <p className="slide-caption">{slides[index].title}</p>
    </div>
  )
}
