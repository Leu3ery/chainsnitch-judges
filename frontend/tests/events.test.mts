import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { applyEvent, empty, restore } from '../app/state.ts'
import type { CaseEvent } from '../contract/types'
const events: CaseEvent[] = JSON.parse(readFileSync('contract/ronin_events.json', 'utf8'))
const result = events.reduce(applyEvent, empty())
test('Ronin replay keeps both transfers and exact wei', () => {
  assert.equal(result.nodes.length, 3)
  assert.equal(result.edges.length, 3)
  assert.equal(result.records.get('EV-03')?.summary.amount_wei, '750000000000000000000')
  assert.equal(result.edges[2].reason, 'mixed_funds')
  assert.equal(result.report?.citations.length, 3)
  assert.equal(result.status, 'done')
  assert.equal(events.reduce(applyEvent, result), result)
})
test('restoring and resuming a question produces the same result', () => {
  const first = events.slice(0, events.findIndex((e) => e.type === 'question') + 1)
  const partial = first.reduce(applyEvent, empty())
  assert.equal(partial.status, 'waiting')
  const restored = restore({
    case_id: 'id',
    chain: 1,
    mode: 'live',
    seed_tx: 'tx',
    goal: '',
    model: 'grok',
    events: first,
    status: 'waiting',
    nodes: partial.nodes,
    edges: partial.edges,
    evidence: partial.refs,
    pending_question: partial.question,
  })
  assert.deepEqual(events.reduce(applyEvent, restored), result)
})
