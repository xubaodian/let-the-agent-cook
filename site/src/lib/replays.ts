export type TraceChapter = {
  start: number
  end: number
  title: string
  summary: string
}

export type TraceEvent = { seq: number; name: string; detail: string }

type StageTrace = {
  seconds: number
  modelCalls: number
  toolCalls: number
  toolErrors: number
  peakInputTokens?: number
  callsPath?: string
  chapters?: TraceChapter[]
  events: TraceEvent[]
}

export type ReplayStep = {
  id: string
  seq?: number
  title: string
  detail: string
  events?: string[]
  request?: string
  trace?: StageTrace
  principle?: { note?: string; anchor: string; label: string }
  output?: string
}

export type Preview =
  | { id: string; kind: "slides"; label: string; slides: { path: string; title: string }[] }
  | { id: string; kind: "html"; label: string; path: string; title: string }
  | { id: string; kind: "poster"; label: string; path: string; image: string; title: string }
  | {
      id: string
      kind: "video"
      label: string
      path: string
      image: string
      title: string
      chapters: { start: number; title: string; summary: string }[]
    }

export type Replay = {
  version: 1
  provenance?: string
  steps: ReplayStep[]
  previews: Preview[]
  downloads: { path: string; label: string }[]
}

const replays = import.meta.glob<Replay>("../data/replays/*.json", {
  eager: true,
  import: "default",
})

export function getReplay(id: string) {
  const replay = replays["../data/replays/" + id + ".json"]
  if (!replay || replay.version !== 1 || replay.steps.length === 0) {
    throw new Error("Missing or invalid replay for " + id)
  }
  const outputIds = new Set(replay.previews.map((preview) => preview.id))
  for (const step of replay.steps) {
    if (step.output && !outputIds.has(step.output)) {
      throw new Error("Missing preview " + step.output + " for replay " + id)
    }
  }
  return replay
}
