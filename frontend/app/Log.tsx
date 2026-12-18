import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp,
  ChevronRight,
  CodeXml,
  Globe,
  LoaderCircle,
  Search,
  Waypoints,
  UserRound,
  MessageCircleQuestion,
  TriangleAlert,
  Binary,
} from 'lucide-react'
import type { CaseEvent } from '../contract/types'
import { Chip, type OpenRecord, type Send } from './Records'
import { human, short, type Trace } from './state'

const tools: Record<string, string> = {
  inspect_tx: 'Inspect transaction',
  explore_address: 'Explore address',
  update_graph: 'Update graph',
  web_search: 'Web',
  x_search: 'X',
  code_execution: 'Python',
  check_thorchain_swap: 'Check swap',
  ask_investigator: 'Ask investigator',
}
function LogEntry({
  event,
  result,
  open,
  running,
}: {
  event: CaseEvent
  result?: Extract<CaseEvent, { type: 'tool_result' }>['data']
  open: OpenRecord
  running: boolean
}) {
  const { type, data } = event
  switch (type) {
    case 'thought':
      return <p>{data.text}</p>
    case 'question':
      return (
        <p className="message">
          <MessageCircleQuestion />
          {data.text}
        </p>
      )
    case 'steer':
      return (
        <p className="message">
          <UserRound />
          {data.text || human(data.action) + ' ' + short(data.node_id?.split(':').pop() || '')}
        </p>
      )
    case 'error':
      return (
        <p className="warning">
          <TriangleAlert /> {data.message}
        </p>
      )
    case 'tool_call': {
      const Icon =
        data.tool === 'update_graph'
          ? Waypoints
          : data.tool === 'code_execution'
            ? CodeXml
            : data.origin === 'server'
              ? Globe
              : data.tool === 'inspect_tx'
                ? Binary
                : Search
      return (
        <div className={'tool ' + data.tool}>
          <details>
            <summary>
              <i className="symbol">
                <Icon />
              </i>
              {tools[data.tool] || human(data.tool)}
              {!result && running ? (
                <LoaderCircle className="spin push" />
              ) : (
                <ChevronRight className="push chevron" />
              )}
            </summary>
            <pre>{JSON.stringify(data.args, null, 2)}</pre>
            {result && <div className={result.ok ? '' : 'warning'}>{result.error || result.summary}</div>}
          </details>
          {result && (
            <div className={'result ' + (!result.ok ? 'warning' : '')} title={result.summary}>
              <span>{result.error || result.summary}</span>
              {result.ev_ids.map((id) => (
                <Chip key={id} id={id} open={open} />
              ))}
            </div>
          )}
        </div>
      )
    }
    default:
      return null
  }
}
export function Log({
  trace,
  open,
  send,
  busy,
  running,
}: {
  trace: Trace
  open: OpenRecord
  send?: Send
  busy: boolean
  running: boolean
}) {
  const scroll = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [text, setText] = useState('')
  const { events, question } = trace
  const results = new Map(events.filter((e) => e.type === 'tool_result').map((e) => [e.data.call_id, e.data]))
  const finish = events.find((e) => e.type === 'case_finished')?.data
  useEffect(() => {
    if (scroll.current && follow.current && running) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [events, running])
  const answer = (value: string) =>
    send?.(
      question
        ? { action: 'answer', question_id: question.question_id, text: value }
        : { action: 'message', text: value },
    )
  return (
    <>
      <div className="log-heading row">
        Agent log{running && !question && <LoaderCircle className="spin push" />}
      </div>
      <div
        ref={scroll}
        className="log"
        onScroll={(e) => {
          const el = e.currentTarget
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 45
        }}
      >
        {events.map((e) =>
          send && e.type === 'question' && e.data.question_id === question?.question_id ? null : (
            <LogEntry
              key={e.seq}
              event={e}
              result={e.type === 'tool_call' ? results.get(e.data.call_id) : undefined}
              open={open}
              running={running}
            />
          ),
        )}
      </div>
      {finish && (
        <footer>
          {finish.steps} steps · {+(finish.duration_ms / 1000).toFixed(1)}s
          {finish.tokens != null && ' · ' + finish.tokens.toLocaleString('en-US') + ' tokens'}
          {finish.cost_usd != null && ' · $' + finish.cost_usd}
        </footer>
      )}
      {send && (
        <form
          className="composer"
          onSubmit={async (e) => {
            e.preventDefault()
            if (text.trim() && (await answer(text.trim()))) setText('')
          }}
        >
          {question && (
            <div className="question">
              <strong>{question.text}</strong>
              {question.options?.map((option) => (
                <button type="button" disabled={busy} key={option} onClick={() => answer(option)}>
                  {option}
                </button>
              ))}
            </div>
          )}
          <div className="row">
            <input
              aria-label="Message investigator"
              placeholder={question ? 'Your answer' : 'Guide the investigation'}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <button className="primary icon" title="Send" disabled={busy || !text.trim()}>
              <ArrowUp />
            </button>
          </div>
        </form>
      )}
    </>
  )
}
