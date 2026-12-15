import { NextRequest, NextResponse } from 'next/server'
import {
  CASE_ID_PATTERN, createSession, DEMO_CODE_PATTERN, matchesDemoCode, readCase,
  readSession, SESSION_COOKIE, SESSION_SECONDS, sessionSigningKey, signCase,
} from '@/lib/medlumina-access'

export const runtime = 'nodejs'
export const maxDuration = 60

const READ = new Set(['health', 'performance'])
const WRITE = new Set(['analyze', 'explain', 'ask', 'forget', 'summarize-report', 'access'])
const LOOPBACK = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/
const MAX_IMAGE_BYTES = 20 * 1024 * 1024
const DEFAULT_VERCEL_IMAGE_BYTES = 4 * 1024 * 1024
const MAX_JSON_BYTES = 64 * 1024
const MAX_RESPONSE_BYTES = 4 * 1024 * 1024
const INVALID_INPUT = 'Check your input and try again.'
const EXPIRED_CASE = 'This analysis expired. Analyze the image again.'
const JSON_FIELDS: Record<string, string[]> = {
  access: ['code'],
  explain: ['case_id', 'finding', 'method', 'polarity', 'verify'],
  forget: ['case_id'],
  ask: ['case_id', 'question', 'report', 'medicines', 'detailed'],
  'summarize-report': ['report'],
}

class RequestError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

function connection(host: string) {
  const token = process.env.MEDLUMINA_PRIVATE_TOKEN ?? ''
  if (!/^[A-Za-z0-9._~+/-]{32,256}={0,2}$/.test(token)) return null

  const address = process.env.MEDLUMINA_API_URL
  if (!address) {
    if (process.env.VERCEL || !LOOPBACK.test(host)) return null
    const port = process.env.MEDLUMINA_FULL_RAG === '1' ? 8092 : process.env.MEDLUMINA_COMBINED === '1' ? 8091 : 8090
    return { address: 'http://127.0.0.1:' + port, token, demoCode: null, maxImageBytes: MAX_IMAGE_BYTES }
  }

  let endpoint: URL
  try {
    endpoint = new URL(address)
  } catch {
    return null
  }
  const demoCode = process.env.MEDLUMINA_DEMO_ACCESS_CODE ?? ''
  if (endpoint.protocol !== 'https:' || endpoint.username || endpoint.password ||
      endpoint.search || endpoint.hash || !DEMO_CODE_PATTERN.test(demoCode) || demoCode === token) {
    return null
  }
  const maxImageBytes = process.env.VERCEL && process.env.VERCEL_SUPPORT_LARGE_REQUEST_BODY !== '1'
    ? DEFAULT_VERCEL_IMAGE_BYTES : MAX_IMAGE_BYTES
  return { address: endpoint.origin + endpoint.pathname.replace(/\/+$/, ''), token, demoCode, maxImageBytes }
}

function reply(value: unknown, status = 200) {
  return NextResponse.json(value, {
    status,
    headers: { 'Cache-Control': 'private, no-store' },
  })
}

async function readBytes(message: Request | Response, limit: number) {
  const length = message.headers.get('content-length')
  if (length !== null && Number(length) > limit) throw new RequestError(413, 'The request is too large.')
  const reader = message.body?.getReader()
  if (!reader) throw new RequestError(400, 'A request body is required.')
  const chunks: Uint8Array[] = []
  let size = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit) {
        void reader.cancel().catch(() => {})
        throw new RequestError(413, 'The request is too large.')
      }
      chunks.push(value)
    }
  } finally {
    reader.releaseLock()
  }
  if (!size) throw new RequestError(400, 'A request body is required.')
  const bytes = new Uint8Array(size)
  let offset = 0
  for (const chunk of chunks) {
    bytes.set(chunk, offset)
    offset += chunk.byteLength
  }
  return bytes
}

function jsonObject(bytes: Uint8Array): Record<string, unknown> {
  const data: unknown = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
  if (data === null || typeof data !== 'object' || Array.isArray(data)) {
    throw new RequestError(422, INVALID_INPUT)
  }
  return data as Record<string, unknown>
}

function isText(value: unknown, max: number, required = false): value is string {
  return typeof value === 'string' && value.length <= max && (!required || value.trim().length > 0)
}

function validateJson(operation: string, data: Record<string, unknown>) {
  if (!Object.keys(data).every((field) => JSON_FIELDS[operation]?.includes(field))) return false
  switch (operation) {
    case 'access':
      return typeof data.code === 'string' && DEMO_CODE_PATTERN.test(data.code)
    case 'explain':
      return isText(data.case_id, 97, true) && isText(data.finding, 64, true) &&
        (data.method === 'classifier' || data.method === 'phrase') &&
        (data.polarity === undefined || data.polarity === 'positive' || data.polarity === 'negative') &&
        (data.verify === undefined || typeof data.verify === 'boolean')
    case 'forget':
      return isText(data.case_id, 97, true)
    case 'ask':
      return isText(data.question, 500, true) &&
        (data.case_id == null || isText(data.case_id, 97, true)) &&
        (data.report === undefined || isText(data.report, 12_000)) &&
        (data.medicines === undefined || (Array.isArray(data.medicines) && data.medicines.length <= 30 &&
          data.medicines.every((value) => typeof value === 'string'))) &&
        (data.detailed === undefined || typeof data.detailed === 'boolean')
    case 'summarize-report':
      return isText(data.report, 12_000, true)
    default:
      return false
  }
}

async function proxy(request: NextRequest, { params }: { params: Promise<{ operation: string }> }) {
  const { operation } = await params
  if (process.env.MEDLUMINA_FULL_RAG === '1' && operation === 'ask') {
    return reply({ error: 'Ask questions through the saved visit.' }, 404)
  }
  const post = request.method === 'POST'
  if (!(post ? WRITE : READ).has(operation)) return reply({ error: 'Unknown operation.' }, 404)

  const host = request.headers.get('host') ?? ''
  const upstream = connection(host)
  if (!upstream) {
    return reply({ error: 'Live analysis is unavailable. You can view the fictional sample from the home page.' }, 503)
  }

  const { demoCode } = upstream
  const origin = request.headers.get('origin')
  const expectedOrigin = `${demoCode ? 'https' : 'http'}://${host}`
  if ((origin && origin !== expectedOrigin) || (demoCode && post && origin !== expectedOrigin) ||
      request.headers.get('sec-fetch-site') === 'cross-site') {
    return reply({ error: 'Open MedLumina directly to use its live demo.' }, 403)
  }

  const signingKey = demoCode ? sessionSigningKey(upstream.token, demoCode) : null
  const sessionId = signingKey ? readSession(request, signingKey) : null
  if (demoCode && !sessionId && operation !== 'access') {
    return reply({ code: 'DEMO_ACCESS_REQUIRED', error: 'Enter the demo access code to use the live GPU.' }, 401)
  }

  const headers: Record<string, string> = { Authorization: `Bearer ${upstream.token}` }
  if (process.env.MEDLUMINA_COMBINED === '1') {
    const cookie = request.cookies.get('ml_session')?.value
    const csrf = request.headers.get('x-csrf-token')
    if (cookie && /^[A-Za-z0-9_-]+$/.test(cookie)) headers.Cookie = 'ml_session=' + cookie
    if (csrf) headers['X-CSRF-Token'] = csrf
  }
  let body: Uint8Array<ArrayBuffer> | string | undefined
  if (post) {
    const image = operation === 'analyze'
    const expected = image ? 'application/octet-stream' : 'application/json'
    if (request.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase() !== expected) {
      return reply({ error: 'Unexpected request format.' }, 415)
    }
    try {
      body = await readBytes(request, image ? upstream.maxImageBytes : MAX_JSON_BYTES)
      if (!image) {
        const data = jsonObject(body)
        if (operation === 'access') {
          if (!demoCode || !signingKey) return reply({ error: 'Unknown operation.' }, 404)
          if (typeof data.code !== 'string' || !validateJson(operation, data) || !matchesDemoCode(demoCode, data.code)) {
            return reply({ error: 'The demo access code is incorrect.' }, 401)
          }
          const response = reply({ authorized: true })
          if (!sessionId) {
            response.cookies.set(SESSION_COOKIE, createSession(signingKey), {
              httpOnly: true, secure: true, sameSite: 'strict', path: '/', maxAge: SESSION_SECONDS,
            })
          }
          return response
        }
        if (!validateJson(operation, data)) throw new RequestError(422, INVALID_INPUT)
        if (operation !== 'summarize-report' && typeof data.case_id === 'string') {
          const caseId = signingKey && sessionId
            ? readCase(signingKey, sessionId, data.case_id)
            : CASE_ID_PATTERN.test(data.case_id) ? data.case_id : null
          if (!caseId) throw new RequestError(404, EXPIRED_CASE)
          data.case_id = caseId
        }
        body = JSON.stringify(data)
      }
    } catch (error) {
      return error instanceof RequestError
        ? reply({ error: error.message }, error.status)
        : reply({ error: 'The request body could not be read. Check the format and retry.' }, 400)
    }
    headers['Content-Type'] = expected
  }

  const timeout = AbortSignal.timeout(post ? 40_000 : 8_000)
  try {
    const response = await fetch(`${upstream.address}/${operation}`, {
      method: request.method, headers, body, cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([request.signal, timeout]),
    })
    if (response.status === 429 || response.status === 503) {
      void response.body?.cancel().catch(() => {})
      return reply({ error: 'The GPU is busy or starting. Try again shortly.' }, response.status)
    }
    if (!response.ok && ![400, 404, 413, 415, 422].includes(response.status)) {
      void response.body?.cancel().catch(() => {})
      return reply({ error: 'The GPU backend could not accept this request.' }, 502)
    }
    if (response.headers.get('content-type')?.split(';', 1)[0] !== 'application/json') {
      void response.body?.cancel().catch(() => {})
      return reply({ error: 'The GPU backend returned an unexpected response.' }, 502)
    }
    const result = jsonObject(await readBytes(response, MAX_RESPONSE_BYTES))
    if (!response.ok) {
      const message = typeof result.detail === 'string' ? result.detail : result.error
      return reply({ error: typeof message === 'string' ? message : INVALID_INPUT }, response.status)
    }
    if (operation === 'health') {
      if (result.ready !== true || result.device !== 'cuda') {
        return reply({ error: 'The GPU is starting. Try again shortly.' }, 503)
      }
      return reply({ ...result, demo_only: Boolean(demoCode), max_image_bytes: upstream.maxImageBytes })
    }
    if (operation === 'analyze' && signingKey && sessionId) {
      if (typeof result.case_id !== 'string' || !CASE_ID_PATTERN.test(result.case_id)) {
        return reply({ error: 'The GPU backend returned an invalid analysis.' }, 502)
      }
      result.case_id = signCase(signingKey, sessionId, result.case_id)
    }
    return reply(result)
  } catch (error) {
    if (timeout.aborted) return reply({ error: 'The GPU request timed out. Try again shortly.' }, 504)
    if (error instanceof SyntaxError || error instanceof RequestError) {
      return reply({ error: 'The GPU backend returned an unexpected response.' }, 502)
    }
    return reply({ error: 'The GPU backend is unavailable. Try again shortly.' }, 503)
  }
}

export const GET = proxy
export const POST = proxy
