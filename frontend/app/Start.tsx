import { useEffect, useState } from 'react'
import { ArrowRight, ChevronRight, History, RefreshCw, PlayCircle, Plus } from 'lucide-react'
import type { CaseSummary, CreateCase, HealthResponse, PresetCase, ReplayInfo } from '../contract/types'
import { api } from './client'
import { chainName, short, human } from './state'

export function Brand() {
  return (
    <a className="brand row" href="#new" aria-label="ChainSnitch">
      <span className="brand-mark" />
      <span className="brand-name" />
    </a>
  )
}

export default function Start({ history }: { history: boolean }) {
  const [presets, setPresets] = useState<PresetCase[]>([])
  const [replays, setReplays] = useState<ReplayInfo[]>([])
  const [cases, setCases] = useState<CaseSummary[]>()
  const [health, setHealth] = useState<HealthResponse>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const [chain, setChain] = useState<CreateCase['chain']>(1)
  const [seed, setSeed] = useState('')
  const [goal, setGoal] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    function load<T>(path: string, save: (value: T) => void) {
      api<T>(path, undefined, signal)
        .then(save)
        .catch((e) => {
          if (!signal.aborted) setError(e.message)
        })
    }
    load<HealthResponse>('health', setHealth)
    load<ReplayInfo[]>('replays', setReplays)
    if (history) load<CaseSummary[]>('cases', setCases)
    else load<PresetCase[]>('presets', setPresets)
    return () => controller.abort()
  }, [retry, history])
  async function start(data: CreateCase) {
    setBusy(true)
    setError('')
    try {
      const created = await api<{ case_id: string }>('cases', data)
      window.location.hash = 'case/' + encodeURIComponent(created.case_id)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }
  const disabled = busy || !health?.grok_configured
  return (
    <div className="start">
      <header className="row">
        <Brand />
        <a className="button push" href={history ? '#new' : '#cases'}>
          {history ? (
            <>
              <Plus />
              New case
            </>
          ) : (
            <>
              <History />
              Cases
            </>
          )}
        </a>
      </header>
      <main>
        <h1>{history ? 'Cases' : 'New investigation'}</h1>
        {(error || health?.grok_configured === false) && (
          <div className="notice row">
            {error || 'Live investigations require a Grok API key on the server.'}
            <button
              className="icon ghost push"
              title="Retry"
              onClick={() => {
                setError('')
                setRetry((x) => x + 1)
              }}
            >
              <RefreshCw />
            </button>
          </div>
        )}
        {history ? (
          <div className="list">
            {cases?.length ? (
              cases.map((c) => (
                <a href={'#case/' + encodeURIComponent(c.case_id)} key={c.case_id}>
                  <span>
                    {c.goal || short(c.seed_tx ?? c.seed_address ?? c.case_id)}
                    <small>
                      {chainName(c.chain)} · {short(c.seed_tx ?? c.seed_address ?? c.case_id)}
                    </small>
                  </span>
                  <small className="push">{human(c.status)}</small>
                  <ChevronRight />
                </a>
              ))
            ) : (
              <p>{cases ? 'No saved cases' : error ? 'Case history unavailable' : 'Loading cases…'}</p>
            )}
          </div>
        ) : (
          <>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                const target = seed.length === 42 ? { address: seed } : { tx_hash: seed }
                start({ chain, ...target, goal: goal.trim() || undefined })
              }}
            >
              <label htmlFor="seed">Transaction hash or wallet address</label>
              <div className="row">
                <select
                  aria-label="Chain"
                  value={chain}
                  onChange={(e) => setChain(Number(e.target.value) as CreateCase['chain'])}
                >
                  <option value="1">Ethereum</option>
                  <option value="43114">Avalanche</option>
                </select>
                <input
                  id="seed"
                  required
                  value={seed}
                  spellCheck={false}
                  onChange={(e) => setSeed(e.target.value.trim())}
                  pattern="0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})"
                  title="0x followed by 40 or 64 hexadecimal characters"
                  placeholder="0x…"
                />
              </div>
              <label htmlFor="goal">
                Goal <small>Optional</small>
              </label>
              <input
                id="goal"
                value={goal}
                onChange={(e) => setGoal(e.target.value)}
                placeholder="Where did the funds go?"
              />
              <button className="primary" disabled={disabled}>
                {busy ? 'Starting…' : 'Start investigation'}
                <ArrowRight />
              </button>
            </form>
            {presets.length > 0 && (
              <>
                <h3>Live presets</h3>
                <div className="list">
                  {presets.map((p) => (
                    <button
                      key={p.id}
                      disabled={disabled}
                      onClick={() => start({ chain: p.chain, tx_hash: p.tx_hash, goal: p.default_goal })}
                    >
                      <span>
                        {p.title}
                        <small>{p.subtitle}</small>
                      </span>
                      <ArrowRight className="push" />
                    </button>
                  ))}
                </div>
              </>
            )}
          </>
        )}
        {!!replays.length && (
          <>
            <h3>Recorded runs</h3>
            <div className="list">
              {replays.map((r) => (
                <a key={r.name} href={'#replay/' + encodeURIComponent(r.name)}>
                  <PlayCircle />
                  {r.title}
                  <small className="push">{chainName(r.chain)}</small>
                  <ChevronRight />
                </a>
              ))}
            </div>
          </>
        )}
        <a className="sample-link row" href="#example">
          <PlayCircle />
          Open Ronin example
          <ChevronRight />
        </a>
      </main>
    </div>
  )
}
