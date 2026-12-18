import type { CaseEvent } from '../contract/types'

export async function api<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch('/api/' + path, {
    signal,
    cache: 'no-store',
    ...(body
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : {}),
  })
  const data = await res.json().catch(() => null)
  if (!res.ok || !data)
    throw new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.[0]?.msg || 'Request failed (' + res.status + ').',
    )
  return data
}

const types = [
  'case_started',
  'thought',
  'tool_call',
  'tool_result',
  'evidence',
  'graph_patch',
  'steer',
  'question',
  'report',
  'case_finished',
  'error',
] satisfies CaseEvent['type'][]

export function subscribe(
  path: string,
  seq: number,
  receive: (event: CaseEvent) => void,
  notice: (message: string) => void,
) {
  const stream = new EventSource('/api/' + path + '/stream?after_seq=' + Math.max(seq, 0))
  stream.onopen = () => notice('')
  for (const type of types)
    stream.addEventListener(type, (frame) => {
      // A named "error" frame carries data. A transport error does not.
      if (!(frame instanceof MessageEvent)) {
        notice(
          stream.readyState === EventSource.CLOSED ? 'Stream closed. Reload to reconnect.' : 'Reconnecting…',
        )
        return
      }
      try {
        const event: CaseEvent = JSON.parse(frame.data)
        receive(event)
        if (event.type === 'case_finished') stream.close()
      } catch {
        notice('Invalid event received. Reload to restore the case.')
        stream.close()
      }
    })
  return () => stream.close()
}
