// The typed client for the backend's HTTP API: the shapes it sends and receives, and one
// function per endpoint. Vite proxies `/api` and `/health` to the backend on :8000.

/**
 * A field of the axis registry: Language, Narrative, Consciousness, Philosophy, Affective
 * or Stylistic.
 */
export type FieldCode = 'L' | 'N' | 'C' | 'P' | 'A' | 'S'

/** One of the 30 axes, as `GET /api/axes` returns it. */
export interface AxisDef {
  id: string
  field: FieldCode
  name: string
  kind: 'scalar' | 'forced_choice'
  definition: string
  anchors: Record<number, string> | null
  choices: string[] | null
  watch_for: string[]
}

/** One axis's score in a rating: the value, and the rater's confidence from 1 to 5. */
export interface AxisScore {
  axis_id: string
  value: number
  confidence: number
}

/** A complete rating of one segment by one rater. */
export interface Rating {
  segment_id: string
  rater_id: string
  axes_version: number
  scores: AxisScore[]
  flagged: boolean
  created_at: string
}

/** A stored rating, with the segment it belongs to and the segment's word count. */
export interface RateResponse {
  rating: Rating
  segment_id: string
  word_count: number
}

export const FIELD_NAMES: Record<FieldCode, string> = {
  L: 'Language',
  N: 'Narrative',
  C: 'Consciousness',
  P: 'Philosophy',
  A: 'Affective',
  S: 'Stylistic',
}

export const FIELD_ORDER: FieldCode[] = ['L', 'N', 'C', 'P', 'A', 'S']

async function detail(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (body && typeof body.detail === 'string') return body.detail
  } catch {
    /* non-JSON error body */
  }
  return `HTTP ${res.status}`
}

/**
 * Fetches the 30-axis registry.
 *
 * @returns The axes, in field order.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function fetchAxes(): Promise<AxisDef[]> {
  const res = await fetch('/api/axes')
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as AxisDef[]
}

/**
 * Rates pasted prose with a model rater, and stores the segment and its rating.
 *
 * @param body - The text, an optional title or segment id, and the rater.
 * @returns The rating, the segment's id and its word count.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function rateSegment(body: {
  text: string
  title?: string
  segment_id?: string
  rater?: string
}): Promise<RateResponse> {
  const res = await fetch('/api/rate', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as RateResponse
}

/** One corpus segment in the list: its id, word count, source and raters. */
export interface SegmentSummary {
  id: string
  word_count: number | null
  source: string | null
  rater_ids: string[]
  rating_count: number
}

/**
 * One corpus segment in full: its text and frontmatter, with every rating stored for it.
 */
export interface SegmentDetail {
  id: string
  text: string
  word_count?: number | null
  source?: string | null
  origin?: string | null
  ratings: Rating[]
  [key: string]: unknown
}

/**
 * Fetches the corpus segments.
 *
 * @returns One summary per segment, in id order.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function fetchSegments(): Promise<SegmentSummary[]> {
  const res = await fetch('/api/segments')
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as SegmentSummary[]
}

/**
 * Fetches one segment in full.
 *
 * @param id - The segment's id.
 * @returns The segment.
 * @throws {@link Error} If the request fails (404 when there is no such segment), with
 *   the server's detail as its message.
 */
export async function fetchSegment(id: string): Promise<SegmentDetail> {
  const res = await fetch(`/api/segments/${encodeURIComponent(id)}`)
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as SegmentDetail
}

/* M7: a human rating of an existing corpus segment (no model call) */
/**
 * Stores a human rating of an existing corpus segment.
 *
 * @param body - The segment, the rater's handle, and a score for every axis.
 * @returns The stored rating, the segment's id and its word count.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function rateManual(body: {
  segment_id: string
  rater_name: string
  scores: AxisScore[]
}): Promise<RateResponse> {
  const res = await fetch('/api/rate/manual', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as RateResponse
}

/* --- M3: the coordinate system --- */

/**
 * A locked factor of C-space: its derived label, explained variance and top-loading axes.
 */
export interface CFactor {
  id: string
  label: string
  explained_variance: number
  top_axes: [string, number][]
}

/** A fitted segment's place on the C-space map. */
export interface CSpacePoint {
  segment_id: string
  profile: string | null
  pair: string | null
  coords: number[]
}

/** The fitted C-space map: its factors, the residual, and every fitted segment. */
export interface CSpace {
  factors: CFactor[]
  residual: number
  n_segments: number
  points: CSpacePoint[]
}

/** A fitted segment near a projected one, by distance in raw score space. */
export interface CNeighbor {
  segment_id: string
  distance: number
  profile: string | null
}

/** A segment projected into C-space, with its nearest fitted neighbours. */
export interface SegmentProjection {
  segment_id: string
  vector: { coords: number[]; residual: number }
  neighbors: CNeighbor[]
}

/**
 * Fetches the fitted C-space map.
 *
 * @returns The map.
 * @throws {@link Error} If the request fails (409 before a projection is fitted), with
 *   the server's detail as its message.
 */
export async function fetchCSpace(): Promise<CSpace> {
  const res = await fetch('/api/cspace')
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as CSpace
}

/**
 * Projects a rated segment into C-space.
 *
 * @param segmentId - The segment.
 * @param k - How many neighbours to return.
 * @returns The segment's vector and its nearest neighbours.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function fetchProjection(segmentId: string, k = 5): Promise<SegmentProjection> {
  const res = await fetch(`/api/segments/${encodeURIComponent(segmentId)}/projection?k=${k}`)
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as SegmentProjection
}

/* --- M4: the generative engine --- */

/** The engine's five operator dials, each 0 to 1, and an optional style seed. */
export interface EngineDials {
  c1: number
  c2: number
  c3: number
  c4: number
  c5: number
  style_seed?: string | null
}

/** A named starting point for the dials. */
export interface EnginePreset {
  id: string
  name: string
  description: string
  dials: EngineDials
}

/** One rendered paragraph, with the state that produced it. */
export interface EngineParagraph {
  index: number
  phase: string
  language_register: string
  emotional_energy: number
  text: string
  objects_seen: string[]
  memory_note: string | null
}

/** The rules the dials compiled to, as the renderer received them. */
export interface ConstraintSpec {
  bands: Record<string, string>
  rules: Record<string, string[]>
  agential_pressure: string
  perception: string
  registers: string[]
  phases: string[]
  style_seed: string | null
}

/** One engine run: its inputs, the compiled rules, the world, and every paragraph. */
export interface GenerationRun {
  dials: EngineDials
  spec: ConstraintSpec
  situation: string
  world: { facts: string[]; objects: string[] }
  paragraphs: EngineParagraph[]
}

/**
 * Fetches the dial presets.
 *
 * @returns The presets.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function fetchPresets(): Promise<EnginePreset[]> {
  const res = await fetch('/api/presets')
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as EnginePreset[]
}

/**
 * Generates prose from the dials.
 *
 * @param body - The dials, the situation, and the paragraph count (1 to 8).
 * @returns The run.
 * @throws {@link Error} If the request fails, with the server's detail as its message.
 */
export async function generateProse(body: {
  dials: EngineDials
  situation: string
  paragraphs: number
}): Promise<GenerationRun> {
  const res = await fetch('/api/generate', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(await detail(res))
  return (await res.json()) as GenerationRun
}
