import { defineCollection } from "astro:content"
import { glob } from "astro/loaders"
import { z } from "astro/zod"

const entry = {
  title: z.string(),
  description: z.string(),
  date: z.coerce.date(),
  topic: z.string(),
  sourcePath: z.string().optional(),
  sourceFiles: z.array(z.object({ path: z.string(), label: z.string() })).optional(),
}

const notes = defineCollection({
  loader: glob({ pattern: "**/*.md", base: "./src/content/notes" }),
  schema: z.object({
    ...entry,
    hasDemos: z.boolean().optional(),
    readingOrder: z.number().int().positive().optional(),
  }),
})

const cases = defineCollection({
  loader: glob({ pattern: "**/*.md", base: "./src/content/cases" }),
  schema: z.object({
    ...entry,
    sourcePath: z.string(),
    setupPath: z.string().optional(),
    command: z.string().optional(),
    replay: z.string().optional(),
    relatedNote: z.string().optional(),
    cover: z.object({ path: z.string(), alt: z.string() }).optional(),
  }),
})

const id = z.string().regex(/^[a-z0-9]+(?:-[a-z0-9]+)*$/)
const works = defineCollection({
  loader: glob({ pattern: "*.json", base: "./src/content/works" }),
  schema: z.object({
    title: z.string().trim().min(1).max(100),
    summary: z.string().trim().min(1).max(300),
    kind: z.enum(["slides", "website", "game", "poster", "video"]),
    cover: z.string().regex(/^(?:replays|covers)\/(?:[a-z0-9_-]+\/)*[a-z0-9_-]+\.(?:webp|png|jpe?g)$/),
    order: z.number().int().default(100),
    featured: z.boolean().default(false),
    replay: id.optional(),
    output: id.optional(),
    launchUrl: z.string().regex(/^https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev\/$/).optional(),
    revision: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  }).strict().refine(w => w.launchUrl ? !w.replay && !w.output : !!w.replay && !!w.output,
    "Choose a published Worker or a local replay output."),
})

export const collections = { notes, cases, works }
