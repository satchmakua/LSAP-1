import { useEffect, useState, type FormEvent, type ReactElement } from 'react'
import {
  fetchAxes,
  fetchCSpace,
  fetchProjection,
  rateSegment,
  type AxisDef,
  type CSpace,
  type Rating,
  type SegmentProjection,
} from './api'
import { ScoresView } from './components/ScoresView'
import { CSpaceMap } from './components/CSpaceMap'
import { EngineConsole } from './components/EngineConsole'
import { ManualRater } from './components/ManualRater'
import './App.css'

const RATERS = [
  { id: 'claude-opus-4-8', label: 'Opus 4.8 (canonical)' },
  { id: 'claude-haiku-4-5', label: 'Haiku 4.5 (fast)' },
]

/**
 * The app: the Instrument tab (rate a passage by model or by hand, see its scores and its
 * place in C-space) and the Engine tab.
 */
export default function App(): ReactElement {
  const [axes, setAxes] = useState<AxisDef[] | null>(null)
  const [axesError, setAxesError] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [title, setTitle] = useState('')
  const [rater, setRater] = useState(RATERS[0].id)
  const [rating, setRating] = useState<Rating | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cspace, setCspace] = useState<CSpace | null>(null)
  const [proj, setProj] = useState<SegmentProjection | null>(null)
  const [tab, setTab] = useState<'instrument' | 'engine'>('instrument')
  const [mode, setMode] = useState<'model' | 'human'>('model')

  useEffect(() => {
    // `npm run dev` starts the page before the API has finished booting, so the first
    // request can fail. Retry briefly instead of leaving a stale "not reachable" notice.
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = (attempt: number) => {
      fetchAxes()
        .then((a) => {
          if (cancelled) return
          setAxes(a)
          setAxesError(null)
        })
        .catch((e: unknown) => {
          if (cancelled) return
          setAxesError(String(e))
          if (attempt < 6) timer = setTimeout(() => load(attempt + 1), 1500)
        })
    }
    load(0)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [])

  useEffect(() => {
    // Wait for the API to answer before asking for the map. It stays hidden (409) until
    // a projection has been fitted (scripts/fit_projection.py).
    if (!axes) return
    fetchCSpace()
      .then(setCspace)
      .catch(() => setCspace(null))
  }, [axes])

  const words = text.trim() ? text.trim().split(/\s+/).length : 0
  const outOfRange = words > 0 && (words < 1000 || words > 3000)

  async function onRate(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const res = await rateSegment({ text, title: title || undefined, rater })
      setRating(res.rating)
      try {
        setProj(await fetchProjection(res.segment_id))
      } catch {
        setProj(null) // no fitted projection yet
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className={tab === 'instrument' && mode === 'human' ? 'app app-wide' : 'app'}>
      <header>
        <h1>LSAP-1 · {tab === 'instrument' ? 'Rater Studio' : 'Engine Console'}</h1>
        <nav className="tabs">
          <button
            type="button"
            className={tab === 'instrument' ? 'active' : ''}
            onClick={() => setTab('instrument')}
          >
            Instrument
          </button>
          <button
            type="button"
            className={tab === 'engine' ? 'active' : ''}
            onClick={() => setTab('engine')}
          >
            Engine
          </button>
        </nav>
      </header>

      {axesError && (
        <p className="error" role="alert">
          Backend not reachable ({axesError}). Start it with <code>npm run dev</code>.
        </p>
      )}

      {tab === 'engine' && <EngineConsole axes={axes} />}

      {tab === 'instrument' && (
        <>
      <div className="mode-switch" role="group" aria-label="rating mode">
        <button
          type="button"
          className={mode === 'model' ? 'active' : ''}
          onClick={() => setMode('model')}
        >
          Model rating
        </button>
        <button
          type="button"
          className={mode === 'human' ? 'active' : ''}
          onClick={() => setMode('human')}
        >
          Human scoring
        </button>
      </div>

      {mode === 'human' && <ManualRater axes={axes} />}

      {mode === 'model' && (
        <>
      <p className="subtitle">Score a prose segment on the 30 observable-feature axes.</p>
      <form className="rate-form" onSubmit={onRate}>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Paste a coherent scene, ~1,000–3,000 words…"
          rows={10}
        />
        <div className="controls">
          <input
            className="title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title (optional)"
          />
          <select value={rater} onChange={(e) => setRater(e.target.value)} aria-label="rater">
            {RATERS.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
          <button type="submit" disabled={busy || !text.trim() || !axes}>
            {busy ? 'Rating…' : 'Rate'}
          </button>
          <span className={`wc ${outOfRange ? 'wc-warn' : ''}`}>
            {words} words{outOfRange ? ' — outside 1,000–3,000' : ''}
          </span>
        </div>
      </form>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {rating && axes && <ScoresView axes={axes} rating={rating} />}
        </>
      )}

      {cspace && (
        <CSpaceMap
          cspace={cspace}
          highlight={proj ? { segment_id: proj.segment_id, coords: proj.vector.coords } : null}
          neighbors={proj?.neighbors}
        />
      )}
        </>
      )}
    </main>
  )
}
