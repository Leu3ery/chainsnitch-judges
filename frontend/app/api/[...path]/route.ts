import type { NextRequest } from 'next/server'

// Keep SSE streaming and forward its resume cursor across reconnects.
async function proxy(request: NextRequest) {
  const base = process.env.CHAINSNITCH_API || 'http://127.0.0.1:8000'
  const { pathname, search } = request.nextUrl
  const headers = new Headers()
  for (const key of ['accept', 'last-event-id', 'content-type']) {
    const value = request.headers.get(key)
    if (value) headers.set(key, value)
  }
  try {
    const upstream = await fetch(base + pathname + search, {
      method: request.method,
      headers,
      cache: 'no-store',
      signal: request.signal,
      body: request.method === 'POST' ? await request.text() : undefined,
    })
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        'Content-Type': upstream.headers.get('content-type') || 'application/json',
        'Cache-Control': 'no-cache, no-transform',
        'X-Accel-Buffering': 'no',
      },
    })
  } catch {
    return Response.json({ detail: 'ChainSnitch API is offline.' }, { status: 503 })
  }
}
export { proxy as GET, proxy as POST }
