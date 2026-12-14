import { NextRequest, NextResponse } from 'next/server'

const READ = new Set(['health', 'performance'])
const WRITE = new Set(['analyze', 'explain', 'ask', 'forget', 'summarize-report'])
const LOOPBACK = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/
const MAX_IMAGE_BYTES = 20 * 1024 * 1024

function reply(value: unknown, status = 200) {
  return NextResponse.json(value, {
    status,
    headers: { 'Cache-Control': 'no-store' },
  })
}

async function proxy(request: NextRequest, { params }: { params: Promise<{ operation: string }> }) {
  const { operation } = await params
  const post = request.method === 'POST'
  if (!(post ? WRITE : READ).has(operation)) return reply({ error: 'Unknown operation.' }, 404)

  const token = process.env.MEDLUMINA_PRIVATE_TOKEN
  const host = request.headers.get('host') ?? ''
  if (process.env.VERCEL || !token || token.length < 32 || !LOOPBACK.test(host)) {
    return reply({ error: 'Live analysis is available on the private GPU installation. You can view the fictional sample from the home page.' }, 503)
  }
  const origin = request.headers.get('origin')
  if ((origin && origin !== `http://${host}`) || request.headers.get('sec-fetch-site') === 'cross-site') {
    return reply({ error: 'Open MedLumina using its local forwarded address.' }, 403)
  }

  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  let body: Uint8Array<ArrayBuffer> | undefined
  if (post) {
    const limit = operation === 'analyze' ? MAX_IMAGE_BYTES : 64 * 1024
    const expected = operation === 'analyze' ? 'application/octet-stream' : 'application/json'
    if (request.headers.get('content-type')?.split(';')[0] !== expected) {
      return reply({ error: 'Unexpected request format.' }, 415)
    }
    const reader = request.body?.getReader()
    if (!reader) return reply({ error: 'A request body is required.' }, 400)
    const chunks: Uint8Array[] = []
    let size = 0
    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        size += value.byteLength
        if (size > limit) {
          void reader.cancel().catch(() => {})
          return reply({ error: 'The request is too large.' }, 413)
        }
        chunks.push(value)
      }
    } catch {
      return reply({ error: 'The upload was interrupted.' }, 400)
    }
    body = new Uint8Array(size)
    let offset = 0
    for (const chunk of chunks) {
      body.set(chunk, offset)
      offset += chunk.byteLength
    }
    headers['Content-Type'] = expected
  }

  try {
    const response = await fetch(`http://127.0.0.1:8090/${operation}`, {
      method: request.method, headers, body, cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(40_000)]),
    })
    if (response.status >= 500 && response.status !== 503) {
      return reply({ error: 'The model could not complete this request. Please try again.' }, 502)
    }
    const result = await response.json()
    if (!response.ok) {
      const error = typeof result.detail === 'string' ? result.detail : result.error
      return reply({ error: typeof error === 'string' ? error : 'Check your input and try again.' }, response.status)
    }
    return reply(result)
  } catch (error) {
    if (error instanceof Error && error.name === 'TimeoutError') {
      return reply({ error: 'The GPU request timed out. Please try again.' }, 504)
    }
    return reply({ error: 'The private GPU backend is unavailable. Please try again when it is ready.' }, 503)
  }
}

export const GET = proxy
export const POST = proxy
