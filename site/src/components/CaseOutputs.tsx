import { useEffect, useRef, useState } from "react"
import { rememberSelection, requestedIndex } from "../lib/query-selection"
import type { Preview, Replay } from "../lib/replays"

function VideoPreview({ preview }: { preview: Extract<Preview, { kind: "video" }> }) {
  const player = useRef<HTMLVideoElement>(null)

  return (
    <div className="video-preview">
      <video ref={player} src={preview.path} poster={preview.image} aria-label={preview.title}
        width="1280" height="720" controls playsInline preload="metadata" />
      <div className="video-chapters" role="group" aria-label="跳转视频章节">
        {preview.chapters.map(({ start, title }) => (
          <button type="button" key={start} onClick={() => {
            if (player.current) player.current.currentTime = start
          }}>
            <span>{Math.floor(start / 60)}:{String(start % 60).padStart(2, "0")}</span> {title}
          </button>
        ))}
      </div>
      <details className="video-transcript">
        <summary>阅读视频要点</summary>
        <ol>{preview.chapters.map(({ start, summary }) => <li key={start}>{summary}</li>)}</ol>
      </details>
    </div>
  )
}

export default function CaseOutputs({ previews, downloads }: Pick<Replay, "previews" | "downloads">) {
  const [selected, setSelected] = useState(0)
  const [slideIndex, setSlideIndex] = useState(0)
  const preview = previews[selected]

  useEffect(() => {
    setSelected(requestedIndex(previews, "output"))
  }, [previews])

  return (
    <section id="outputs" className="case-section" aria-labelledby="outputs-title">
      <div className="section-heading">
        <h2 id="outputs-title">交付产物</h2>
        <a className="text-link" href="#replay">返回回放 <span aria-hidden="true">↑</span></a>
      </div>
      <div className="output-panel">
        <div className="output-bar">
          {previews.length > 1 && (
            <div className="output-picker" role="group" aria-label="选择预览">
              {previews.map((item, i) => (
                <button key={item.id} type="button" aria-pressed={i === selected} onClick={() => {
                  setSelected(i)
                  setSlideIndex(0)
                  rememberSelection("output", item.id)
                }}>{item.label}</button>
              ))}
            </div>
          )}
          <div className="downloads">
            {downloads.map(({ path, label }) => (
              <a key={path} className="text-link" href={path} download>{label} <span aria-hidden="true">↓</span></a>
            ))}
          </div>
        </div>
        {preview?.kind === "slides" && (
          <div className="slide-viewer">
            <img src={preview.slides[slideIndex].path} width="1040" height="585" alt={preview.slides[slideIndex].title} loading="lazy" />
            {preview.slides.length > 1 && (
              <div className="slide-controls" role="group" aria-label="幻灯片翻页">
                <button type="button" onClick={() => setSlideIndex(slideIndex - 1)} disabled={slideIndex === 0}>上一页</button>
                <span aria-live="polite">{slideIndex + 1} / {preview.slides.length}</span>
                <button type="button" onClick={() => setSlideIndex(slideIndex + 1)} disabled={slideIndex === preview.slides.length - 1}>下一页</button>
              </div>
            )}
            <p className="slide-caption">{preview.slides[slideIndex].title}</p>
          </div>
        )}
        {preview?.kind === "html" && (
          <div className="dashboard-preview">
            <iframe src={preview.path} title={preview.title} sandbox="allow-scripts" loading="lazy" />
            <a className="text-link" href={preview.path} target="_blank" rel="noopener noreferrer">单独打开网页 <span aria-hidden="true">↗</span></a>
          </div>
        )}
        {preview?.kind === "poster" && (
          <figure className="poster-viewer">
            <img src={preview.image} width="849" height="1200" alt={preview.title} loading="lazy" />
            <figcaption><a className="text-link" href={preview.path} target="_blank" rel="noopener noreferrer">打开原尺寸 PDF <span aria-hidden="true">↗</span></a></figcaption>
          </figure>
        )}
        {preview?.kind === "video" && <VideoPreview key={preview.id} preview={preview} />}
      </div>
    </section>
  )
}
