import type {
  CaseEvent,
  CaseSnapshot,
  GraphEdge,
  GraphNode,
  Evidence,
  ReportData,
  QuestionData,
  CaseSummary,
} from '../contract/types'

export type Trace = {
  seq: number
  events: CaseEvent[]
  nodes: GraphNode[]
  edges: GraphEdge[]
  records: Map<string, Evidence>
  refs: CaseSnapshot['evidence']
  status: CaseSummary['status']
  report?: ReportData
  question?: QuestionData
}
export function empty(): Trace {
  return { seq: -1, events: [], nodes: [], edges: [], records: new Map(), refs: [], status: 'running' }
}
function put<T extends { id: string }>(list: T[], item: T) {
  return list.some((x) => x.id === item.id) ? list.map((x) => (x.id === item.id ? item : x)) : [...list, item]
}
export function applyEvent(previous: Trace, event: CaseEvent): Trace {
  if (event.seq <= previous.seq) return previous
  const s = { ...previous, events: [...previous.events, event], seq: event.seq }
  const { type, data } = event
  switch (type) {
    case 'graph_patch':
      for (const op of data.ops) {
        switch (op.op) {
          case 'upsert_node':
            s.nodes = put(s.nodes, op.node)
            break
          case 'upsert_edge':
            s.edges = put(s.edges, op.edge)
            break
          case 'remove_edge':
            s.edges = s.edges.filter((x) => x.id !== op.id)
            break
          case 'remove_node':
            s.nodes = s.nodes.filter((x) => x.id !== op.id)
            s.edges = s.edges.filter((x) => x.from !== op.id && x.to !== op.id)
        }
      }
      break
    case 'evidence':
      s.records = new Map(s.records).set(data.ev_id, data)
      if (!s.refs.some((x) => x.ev_id === data.ev_id)) s.refs = [...s.refs, data]
      break
    case 'question':
      s.question = data
      s.status = 'waiting'
      break
    case 'steer':
      if (
        s.question &&
        ((data.action === 'answer' && data.question_id === s.question.question_id) ||
          ['stop', 'deep_dive', 'message'].includes(data.action))
      ) {
        s.question = undefined
        s.status = 'running'
      }
      break
    case 'tool_result':
      if (data.tool === 'ask_investigator' && s.status === 'waiting') {
        s.question = undefined
        s.status = 'running'
      }
      break
    case 'report':
      s.report = data
      break
    case 'error':
      if (!data.recoverable) {
        s.status = 'error'
        s.question = undefined
      }
      break
    case 'case_finished':
      s.status = data.status
      s.question = undefined
      break
  }
  return s
}
export function restore(snapshot: CaseSnapshot): Trace {
  const { nodes, edges, status, report, pending_question, evidence, events } = snapshot
  return {
    ...events.reduce(applyEvent, empty()),
    nodes,
    edges,
    status,
    report,
    question: pending_question,
    refs: evidence,
  }
}
export const active = (status: Trace['status']) => status === 'running' || status === 'waiting'
export const short = (value: string) =>
  value.length > 16 ? value.slice(0, 6) + '…' + value.slice(-4) : value
export const chainName = (chain: number | 'btc') =>
  chain === 1 ? 'Ethereum' : chain === 'btc' ? 'Bitcoin' : 'Avalanche'
export const human = (name: string) => name.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
