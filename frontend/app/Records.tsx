import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ArrowUpRight, Check, ChevronRight, Copy, Pin, Scissors, Search, X } from 'lucide-react'
import type { Evidence, GraphEdge, GraphNode, ReportData, SteerRequest } from '../contract/types'
import { api } from './client'
import { chainName, human, type Trace } from './state'

export type Selection = { record: string } | { node: string } | { edge: string }
export type OpenRecord = (id: string) => void
export type Send = (request: SteerRequest) => Promise<boolean>

export function Chip({ id, open, invalid }: { id: string; open: OpenRecord; invalid?: boolean }) {
  return (
    <button
      className={'chip ' + (invalid ? 'danger' : '')}
      title={invalid ? 'Citation could not be verified' : 'Inspect evidence'}
      onClick={() => open(id)}
    >
      {id}
      {invalid && ' !'}
    </button>
  )
}
export function Report({ report, open }: { report: ReportData; open: OpenRecord }) {
  const bad = report.citations.filter((c) => !c.ok)
  return (
    <article className="report">
      {!!bad.length && (
        <p className="warning">
          Unverified citations{' '}
          {bad.map((c) => (
            <Chip key={c.ev_id} id={c.ev_id} invalid open={open} />
          ))}
        </p>
      )}
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          img: () => null,
          a: ({ href, children }) => {
            if (href?.startsWith('#record-')) {
              const id = href.slice(8)
              return <Chip id={id} open={open} invalid={bad.some((c) => c.ev_id === id)} />
            }
            return href && /^https?:\/\//i.test(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <>{children}</>
            )
          },
        }}
      >
        {report.markdown.replace(/\[(EV-\d+)\](?!\()/g, '[$1](#record-$1)')}
      </Markdown>
    </article>
  )
}

export function RecordList({ refs, open }: { refs: Trace['refs']; open: OpenRecord }) {
  return (
    <div className="list records">
      {refs.length ? (
        refs.map((r) => (
          <button key={r.ev_id} onClick={() => open(r.ev_id)}>
            <code>{r.ev_id}</code>
            <span>{r.title}</span>
            <small className="push">{chainName(r.chain)}</small>
            <ChevronRight />
          </button>
        ))
      ) : (
        <p>No evidence yet</p>
      )}
    </div>
  )
}
export function CopyText({ value, label = 'Copy' }: { value: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button
      className="ghost icon"
      title={done ? 'Copied' : label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value)
          setDone(true)
          setTimeout(() => setDone(false), 1400)
        } catch {
          window.prompt('Copy this value', value)
        }
      }}
    >
      {done ? <Check /> : <Copy />}
    </button>
  )
}
function Fields({ items }: { items: Record<string, unknown> }) {
  return (
    <dl>
      {Object.entries(items).map(([k, v]) => {
        const value = v == null ? 'Unknown' : typeof v === 'object' ? JSON.stringify(v) : String(v)
        return (
          <div key={k}>
            <dt>{human(k)}</dt>
            <dd>
              {value}
              {value.length >= 32 && <CopyText value={value} />}
            </dd>
          </div>
        )
      })}
    </dl>
  )
}
function EvidenceView({ record, id, path }: { record?: Evidence; id: string; path?: string }) {
  const [fetched, setFetched] = useState<Evidence>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (record || !path) return
    const controller = new AbortController()
    api<Evidence>(path + '/evidence/' + encodeURIComponent(id), undefined, controller.signal)
      .then(setFetched)
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [id, record, path])
  const item = record || fetched
  if (!item) return <p>{error || (path ? 'Loading evidence…' : 'No matching record in this replay.')}</p>
  return (
    <>
      <small>
        {chainName(item.chain)} · {human(item.kind)}
      </small>
      <h2>{item.title}</h2>
      <Fields items={item.summary} />
      {!!item.sources.length && <h3>Sources</h3>}
      {item.sources.map((s, i) => {
        let url: URL | undefined
        try {
          url = new URL(s.url)
        } catch {}
        return (
          <details key={i}>
            <summary>{url?.hostname || s.url}</summary>
            {url && ['https:', 'http:'].includes(url.protocol) && (
              <a href={url.href} target="_blank" rel="noreferrer">
                Open source <ArrowUpRight />
              </a>
            )}
            <Fields items={{ fetched_at: s.fetched_at, ...(s.sha256 ? { 'SHA-256': s.sha256 } : {}) }} />
          </details>
        )
      })}
      <details>
        <summary>Raw JSON</summary>
        <pre>{JSON.stringify(item.raw, null, 2)}</pre>
      </details>
    </>
  )
}

function NodeView({
  node,
  edges,
  open,
  send,
  busy,
}: {
  node: GraphNode
  edges: GraphEdge[]
  open: OpenRecord
  send?: Send
  busy: boolean
}) {
  const ids = new Set(edges.filter((e) => e.from === node.id || e.to === node.id).flatMap((e) => e.ev_ids))
  return (
    <>
      <small>
        {chainName(node.chain)} · {human(node.role)} · {human(node.status)}
      </small>
      <h2>{node.label || 'Address'}</h2>
      <code>{node.address}</code>
      <CopyText value={node.address} />
      {node.label_source && <p>Source · {node.label_source}</p>}
      {node.note && <p>{node.note}</p>}
      {send && (
        <div className="row wrap">
          {(
            [
              ['deep_dive', Search],
              ['prune', Scissors],
              ['pin', Pin],
            ] as const
          ).map(([action, Icon]) => (
            <button
              key={action}
              disabled={
                busy || (action === 'pin' && node.pinned) || (action === 'prune' && node.status === 'pruned')
              }
              onClick={() => send({ action, node_id: node.id })}
            >
              <Icon />
              {human(action)}
            </button>
          ))}
        </div>
      )}
      {ids.size > 0 && (
        <>
          <h3>Evidence</h3>
          {[...ids].map((id) => (
            <Chip key={id} id={id} open={open} />
          ))}
        </>
      )}
    </>
  )
}
export function Inspector({
  selection,
  trace,
  path,
  close,
  open,
  send,
  busy,
}: {
  selection: Selection
  trace: Trace
  path?: string
  close: () => void
  open: OpenRecord
  send?: Send
  busy: boolean
}) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [close])
  useEffect(() => {
    ref.current?.scrollTo(0, 0)
    ref.current?.focus()
  }, [selection])
  const node = 'node' in selection && trace.nodes.find((n) => n.id === selection.node)
  const edge = 'edge' in selection && trace.edges.find((e) => e.id === selection.edge)
  return (
    <aside className="inspector" ref={ref} tabIndex={-1}>
      <header className="row">
        <strong>{'record' in selection ? selection.record : node ? 'Address' : 'Transfer'}</strong>
        <button className="icon ghost push" title="Close inspector" onClick={close}>
          <X />
        </button>
      </header>
      <section>
        {'record' in selection ? (
          <EvidenceView
            key={selection.record}
            id={selection.record}
            record={trace.records.get(selection.record)}
            path={path}
          />
        ) : node ? (
          <NodeView node={node} edges={trace.edges} send={send} open={open} busy={busy} />
        ) : edge ? (
          <>
            <h2>{human(edge.kind)}</h2>
            <p>{edge.note || edge.reason}</p>
            {edge.ev_ids.length ? (
              edge.ev_ids.map((id) => <Chip key={id} id={id} open={open} />)
            ) : (
              <p>No supporting record</p>
            )}
          </>
        ) : (
          <p>Removed from graph</p>
        )}
      </section>
    </aside>
  )
}
