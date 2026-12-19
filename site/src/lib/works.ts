import { getCollection, type CollectionEntry } from "astro:content"
import { getReplay } from "./replays"
import { url } from "./links"

export type Work = CollectionEntry<"works">
export const labels = { slides: "PPT", website: "网站", game: "游戏", poster: "海报", video: "视频" }
export const actions = { slides: "观看演示", website: "打开网站", game: "开始游戏", poster: "查看海报", video: "播放视频" }

export async function works() {
  return (await getCollection("works")).sort((a, b) => a.data.order - b.data.order || a.id.localeCompare(b.id))
}

export function source({ data }: Work) {
  if (!data.replay) return {}
  const replay = getReplay(data.replay)
  const preview = replay.previews.find(p => p.id === data.output)
  const step = replay.steps.find(s => s.output === data.output)
  if (!step || !preview || (preview.kind === "html" ? "website" : preview.kind) !== data.kind) {
    throw new Error("Invalid work reference: " + data.title)
  }
  return {
    preview,
    process: url("cases/" + data.replay + "/?step=" + step.id + "&output=" + preview.id + "#replay"),
    download: preview.kind === "slides" ? replay.downloads.find(d => d.path.endsWith(".pptx")) : undefined,
  }
}
