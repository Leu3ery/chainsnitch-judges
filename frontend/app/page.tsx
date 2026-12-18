'use client'
import { useCallback, useEffect, useState } from 'react'
import {
  Check,
  Download,
  History,
  PanelLeft,
  Pause,
  Play,
  Plus,
  RotateCcw,
  StepForward,
  Square,
  X,
} from 'lucide-react'
import type { CaseEvent, CaseSnapshot, DossierExport, HealthResponse, SteerRequest } from '../contract/types'
import { active, applyEvent, chainName, empty, human, restore, short, type Trace } from './state'
import { api, subscribe } from './client'
import Graph from './Graph'
import { Inspector, RecordList, Report, type Selection, CopyText } from './Records'
import { Log } from './Log'
import Start, { Brand } from './Start'

function download(content: string, filename: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }))
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

function Workspace({ route }: { route: string }) {
  const sample = route === 'example'
  const path = route.startsWith('case/') ? 'cases/' + route.slice(5) : undefined
  const [trace, setTrace] = useState<Trace>(empty)
  const [snapshot, setSnapshot] = useState<CaseSnapshot>()
  const [replay, setReplay] = useState<CaseEvent[]>([])
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [selection, select] = useState<Selection>()
  const [tab, setTab] = useState('Graph')
  const [sidebar, setSidebar] = useState(() => window.innerWidth > 860)
  useEffect(() => {
    const mobile = matchMedia('(max-width:860px)')
    const resize = () => setSidebar(!mobile.matches)
    mobile.addEventListener('change', resize)
    return () => mobile.removeEventListener('change', resize)
  }, [])
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [failed, setFailed] = useState('')
  const count = trace.events.length
  const finished = count === replay.length
  const running = active(trace.status)
  const allow = path && running && snapshot?.mode === 'live'
  const seed = trace.events.find((e) => e.type === 'case_started')?.data
  const hash = seed?.seed.tx_hash ?? snapshot?.seed_tx
  const address = seed?.seed.address ?? snapshot?.seed_address
  const target = hash ?? address
  const chain = seed?.chain || snapshot?.chain
  const title = sample ? 'Ronin exploit' : target ? short(target) : 'Investigation'
  const open = useCallback((record: string) => {
    select({ record })
    if (window.innerWidth <= 860) setSidebar(false)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let disconnect: (() => void) | undefined
    async function load() {
      if (path) {
        const data = await api<CaseSnapshot>(path, undefined, signal)
        if (signal.aborted) return
        const state = restore(data)
        setSnapshot(data)
        setTrace(state)
        if (active(state.status))
          disconnect = subscribe(
            path,
            state.seq,
            (event) => setTrace((prev) => applyEvent(prev, event)),
            setNotice,
          )
      } else {
        const events = sample
          ? ((await import('../contract/ronin_events.json')).default as CaseEvent[])
          : await api<CaseEvent[]>('replays/' + route.slice(7), undefined, signal)
        if (signal.aborted) return
        if (!events.length) throw Error('This replay has no events.')
        const ordered = Array.from(new Map(events.map((e) => [e.seq, e])).values()).sort(
          (a, b) => a.seq - b.seq,
        )
        setReplay(ordered)
        setTrace((sample ? ordered : ordered.slice(0, 1)).reduce(applyEvent, empty()))
        setPlaying(!sample)
      }
    }
    load().catch((e) => {
      if (!signal.aborted) setFailed(e.message)
    })
    return () => {
      controller.abort()
      disconnect?.()
    }
  }, [route, sample, path])

  // Retain the unplayed part of an interval across pauses and speed changes.
  const [clock] = useState(() => ({ elapsed: 0, seq: -1 }))
  useEffect(() => {
    if (!playing || !replay.length) return
    if (finished) {
      setPlaying(false)
      return
    }
    const next = replay[count]
    if (clock.seq !== next.seq) {
      clock.seq = next.seq
      clock.elapsed = 0
    }
    const start = performance.now()
    const wait = Math.max(0, next.t_ms - (replay[count - 1]?.t_ms || 0) - clock.elapsed)
    let fired = false
    const timer = setTimeout(() => {
      fired = true
      clock.elapsed = 0
      setTrace((prev) => applyEvent(prev, next))
    }, wait / speed)
    return () => {
      clearTimeout(timer)
      if (!fired) clock.elapsed += (performance.now() - start) * speed
    }
  }, [playing, replay, finished, count, speed, clock])
  function play() {
    if (finished) {
      clock.elapsed = 0
      setTrace(applyEvent(empty(), replay[0]))
      setTab('Graph')
      select(undefined)
    }
    setPlaying(finished || !playing)
  }
  useEffect(() => {
    if (trace.question && path) setSidebar(true)
  }, [trace.question, path])
  async function send(request: SteerRequest) {
    if (!allow || busy) return false
    setBusy(true)
    try {
      await api(path + '/steer', request)
      if (request.node_id) select(undefined)
      return true
    } catch (e) {
      setError((e as Error).message)
      return false
    } finally {
      setBusy(false)
    }
  }
  async function exportFile() {
    setBusy(true)
    try {
      if (path) {
        const dossier = await api<DossierExport>(path + '/dossier')
        const extra = dossier.markdown.includes(dossier.freeze_request)
          ? ''
          : '\n\n---\n\n' + dossier.freeze_request
        download(dossier.markdown + extra, 'chainsnitch-' + dossier.case_id + '.md')
      } else if (trace.report) download(trace.report.markdown, 'chainsnitch-report.md')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  if (failed)
    return (
      <div className="center">
        {failed}
        <a href="#cases">Back to cases</a>
      </div>
    )
  if (!snapshot && !replay.length) return <Loading />
  return (
    <div className={'workspace ' + (sidebar ? 'expanded' : '')}>
      {sidebar && <button className="scrim" aria-label="Hide activity" onClick={() => setSidebar(false)} />}
      <aside className="sidebar">
        <div className="row">
          <Brand />
          <button className="icon ghost push mobile" title="Close log" onClick={() => setSidebar(false)}>
            <X />
          </button>
        </div>
        <nav className="row">
          <a className="button" href="#new">
            <Plus />
            New case
          </a>
          <a className="button icon" href="#cases" title="Cases">
            <History />
          </a>
        </nav>
        <Log
          trace={trace}
          running={running && !!(path || playing)}
          open={open}
          send={allow ? send : undefined}
          busy={busy}
        />
      </aside>
      <main className="case">
        <header>
          <div className="row case-title">
            <button
              title="Toggle agent log"
              aria-expanded={sidebar}
              className="icon ghost"
              onClick={() => setSidebar(!sidebar)}
            >
              <PanelLeft />
            </button>
            <div className="row heading">
              <h1 title={target}>{title}</h1>
              {target && (
                <CopyText value={target} label={hash ? 'Copy transaction hash' : 'Copy wallet address'} />
              )}
            </div>
            {chain && <span className="network">{chainName(chain)}</span>}
            {!path && <small className="badge">{sample ? 'Example' : 'Recorded run'}</small>}
            <div className="push row actions">
              {!path && (
                <div className="row playback">
                  <button
                    className="icon ghost"
                    onClick={play}
                    title={finished ? 'Replay' : playing ? 'Pause' : 'Play'}
                  >
                    {finished ? <RotateCcw /> : playing ? <Pause /> : <Play />}
                  </button>
                  <button
                    className="icon ghost"
                    title="Next event"
                    disabled={finished}
                    onClick={() => {
                      setPlaying(false)
                      clock.elapsed = 0
                      setTrace(applyEvent(trace, replay[count]))
                    }}
                  >
                    <StepForward />
                  </button>
                  <button
                    className="ghost speed"
                    title="Playback speed"
                    onClick={() => setSpeed(speed === 4 ? 1 : speed * 2)}
                  >
                    {speed}×
                  </button>
                </div>
              )}
              {path && (
                <span className={'row status ' + trace.status}>
                  {trace.status === 'done' && <Check />}
                  {human(trace.status)}
                </span>
              )}
              {allow && (
                <button disabled={busy} onClick={() => send({ action: 'stop' })}>
                  <Square />
                  Stop
                </button>
              )}
              {trace.report && (
                <button
                  className="primary"
                  title={path ? 'Export dossier' : 'Download report'}
                  onClick={exportFile}
                  disabled={busy}
                >
                  <Download />
                  <span>{path ? 'Export dossier' : 'Download'}</span>
                </button>
              )}
            </div>
          </div>
          {(seed?.goal || snapshot?.goal) && (
            <details className="goal">
              <summary aria-label="Investigation goal">
                <span>{seed?.goal || snapshot?.goal}</span>
              </summary>
            </details>
          )}
          <div className="tabs">
            {['Graph', 'Evidence', 'Report'].map((name) => (
              <button
                key={name}
                disabled={name === 'Report' && !trace.report}
                aria-pressed={tab === name}
                onClick={() => {
                  setTab(name)
                  select(undefined)
                }}
              >
                {name}
                {name === 'Evidence' && <small>{trace.refs.length}</small>}
              </button>
            ))}
          </div>
        </header>
        {notice && <div className="notice">{notice}</div>}
        {error && (
          <div className="notice row warning">
            {error}
            <button className="ghost icon push" title="Dismiss" onClick={() => setError('')}>
              <X />
            </button>
          </div>
        )}
        {trace.status === 'error' && (
          <div className="notice warning">
            {trace.events.findLast((e) => e.type === 'error')?.data.message || 'Investigation failed'}
          </div>
        )}
        <div className="content">
          <div className={'view ' + (tab === 'Graph' ? 'canvas' : '')}>
            {tab === 'Graph' ? (
              <Graph
                nodes={trace.nodes}
                edges={trace.edges}
                waiting={running}
                onNode={(n) => select({ node: n.id })}
                onEdge={(e) => (e.ev_ids.length === 1 ? open(e.ev_ids[0]) : select({ edge: e.id }))}
              />
            ) : tab === 'Evidence' ? (
              <RecordList refs={trace.refs} open={open} />
            ) : (
              trace.report && <Report report={trace.report} open={open} />
            )}
          </div>
          {selection && (
            <Inspector
              trace={trace}
              selection={selection}
              path={path}
              send={allow ? send : undefined}
              busy={busy}
              open={open}
              close={() => select(undefined)}
            />
          )}
        </div>
      </main>
    </div>
  )
}

function Loading() {
  return (
    <div className="center" role="status" aria-label="Loading ChainSnitch">
      <span className="brand-stacked" />
    </div>
  )
}

export default function Page() {
  const [route, setRoute] = useState('')
  useEffect(() => {
    function go() {
      setRoute(location.hash.slice(1) || 'new')
    }
    window.addEventListener('hashchange', go)
    if (location.hash) go()
    else
      api<HealthResponse>('health', undefined, AbortSignal.timeout(2500))
        .then((h) => {
          if (!location.hash) setRoute(h.grok_configured ? 'new' : 'example')
        })
        .catch(() => {
          if (!location.hash) setRoute('example')
        })
    return () => window.removeEventListener('hashchange', go)
  }, [])
  if (!route) return <Loading />
  return /^(case|replay)\/[^/]+$|^example$/.test(route) ? (
    <Workspace key={route} route={route} />
  ) : (
    <Start key={route} history={route === 'cases'} />
  )
}
