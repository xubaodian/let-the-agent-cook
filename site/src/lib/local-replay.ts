type ZipMember = {
  method: number
  packed: number
  unpacked: number
  offset: number
}

export type Diagnostic = {
  type: string
  seq: number
  data: Record<string, unknown>
}

const maxDirectory = 2 * 1024 * 1024
const maxMember = 96 * 1024 * 1024
const maxLine = 8 * 1024 * 1024
const decoder = new TextDecoder()

async function members(file: File): Promise<ZipMember[]> {
  const end = new DataView(await file.slice(Math.max(0, file.size - 65_557)).arrayBuffer())
  let footer = end.byteLength - 22
  while (footer >= 0) {
    if (end.getUint32(footer, true) === 0x06054b50 && footer + 22 + end.getUint16(footer + 20, true) === end.byteLength) break
    footer--
  }
  if (footer < 0 || end.getUint16(footer + 4, true) !== 0 || end.getUint16(footer + 6, true) !== 0) {
    throw new Error("无法读取 ZIP 文件目录。")
  }

  const count = end.getUint16(footer + 10, true)
  const size = end.getUint32(footer + 12, true)
  const start = end.getUint32(footer + 16, true)
  if (size > maxDirectory || start + size > file.size) throw new Error("ZIP 文件目录不符合预期。")
  const directory = new DataView(await file.slice(start, start + size).arrayBuffer())
  const traces: ZipMember[] = []
  let offset = 0
  for (let i = 0; i < count; i++) {
    if (offset + 46 > size || directory.getUint32(offset, true) !== 0x02014b50) throw new Error("ZIP 文件目录不完整。")
    const nameLength = directory.getUint16(offset + 28, true)
    const next = offset + 46 + nameLength + directory.getUint16(offset + 30, true) + directory.getUint16(offset + 32, true)
    if (next > size) throw new Error("ZIP 文件目录不完整。")
    const name = decoder.decode(new Uint8Array(directory.buffer, offset + 46, nameLength))
    if (name.endsWith(".model.ndjson") && !name.startsWith("__MACOSX/")) {
      if (directory.getUint16(offset + 8, true) & 1) throw new Error("请使用可直接解压的 Session ZIP。")
      traces.push({
        method: directory.getUint16(offset + 10, true),
        packed: directory.getUint32(offset + 20, true),
        unpacked: directory.getUint32(offset + 24, true),
        offset: directory.getUint32(offset + 42, true),
      })
    }
    offset = next
  }
  if (traces.length === 0) throw new Error("ZIP 内没有找到模型调用日志。")
  return traces
}

async function* diagnostics(file: File, member: ZipMember): AsyncGenerator<Diagnostic> {
  if (member.unpacked > maxMember || member.offset + 30 > file.size) throw new Error("日志大小或位置不符合预期。")
  const header = new DataView(await file.slice(member.offset, member.offset + 30).arrayBuffer())
  if (header.getUint32(0, true) !== 0x04034b50) throw new Error("ZIP 日志文件不完整。")
  const start = member.offset + 30 + header.getUint16(26, true) + header.getUint16(28, true)
  if (start + member.packed > file.size) throw new Error("ZIP 日志文件不完整。")
  if (member.method !== 0 && member.method !== 8) throw new Error("ZIP 使用了当前无法读取的压缩方式。")
  const packed = file.slice(start, start + member.packed).stream()
  const stream = member.method === 8 ? packed.pipeThrough(new DecompressionStream("deflate-raw")) : packed

  const reader = stream.getReader()
  const text = new TextDecoder()
  let remaining = ""
  let bytes = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      bytes += value.byteLength
      if (bytes > member.unpacked) throw new Error("日志解压后的大小不符合预期。")
      remaining += text.decode(value, { stream: true })
      const lines = remaining.split("\n")
      remaining = lines.pop() ?? ""
      if (remaining.length > maxLine) throw new Error("单条日志太长，无法在浏览器打开。")
      for (const line of lines) if (line.trim()) yield JSON.parse(line)
    }
    remaining += text.decode()
    if (remaining.trim()) yield JSON.parse(remaining)
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export async function readLocalRound(file: File, firstRequest: string, targetRequest: string): Promise<Diagnostic[]> {
  const entries = await members(file)
  let selected: ZipMember | undefined
  for (const entry of entries) {
    for await (const row of diagnostics(file, entry)) {
      if (row.type !== "model.request") continue
      if (row.data.request_id === firstRequest) selected = entry
      break
    }
    if (selected) break
  }
  if (!selected) throw new Error("这个 ZIP 和当前案例的会话对不上。")

  const round: Diagnostic[] = []
  for await (const row of diagnostics(file, selected)) {
    if (row.type === "model.request" && row.data.request_id === targetRequest) round.push(row)
    else if (round.length > 0) {
      if (row.type === "model.request" && String(row.data.endpoint).endsWith("/chat/completions")) break
      round.push(row)
    }
  }
  if (round.length === 0) throw new Error("本地日志没有找到这一轮请求。")
  return round
}
