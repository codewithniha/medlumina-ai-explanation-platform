import { NextRequest, NextResponse } from 'next/server'

export const runtime = 'nodejs'

const READ = /^(auth\/me|health|records|records\/[\w-]+\/visits|admin\/doctors|doctor\/shared-visits|visits\/[a-f\d-]+\/review-access|(?:doctor\/)?visits\/[a-f\d-]+(?:\/(?:files\/(?:xray|annotated|comparison)|dicom\/(?:original|deidentified|render)))?)$/i
const WRITE = /^(auth\/(?:login|logout|register\/patient)|session\/(?:start|ask|history|explanation_level)|patient\/lookup|report\/transcribe|dicom\/convert|visits\/[a-f\d-]+\/(?:analysis|review-access)|doctor\/visits\/[a-f\d-]+\/edit\/findings|admin\/doctors\/[a-f\d-]+\/(?:approve|reject))$/i

function error(detail: string, status: number) {
  return NextResponse.json({ detail }, { status, headers: { 'Cache-Control': 'private, no-store' } })
}

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const host = request.headers.get('host') ?? ''
  const token = process.env.MEDLUMINA_PRIVATE_TOKEN
  if (process.env.VERCEL || process.env.MEDLUMINA_COMBINED !== '1' ||
      !/^(?:127\.0\.0\.1|localhost)(?::\d+)?$/.test(host) || !token) {
    return error('The account workspace is available on the private cluster preview.', 503)
  }
  const path = (await context.params).path.join('/')
  const post = request.method === 'POST'
  if (!(post ? WRITE : READ).test(path)) return error('Unknown operation.', 404)
  if ((post && request.headers.get('origin') !== 'http://' + host) ||
      request.headers.get('sec-fetch-site') === 'cross-site') return error('Open MedLumina directly.', 403)
  const headers = new Headers({ Authorization: 'Bearer ' + token })
  const cookie = request.cookies.get('ml_session')?.value
  if (cookie && /^[A-Za-z0-9_-]+$/.test(cookie)) headers.set('Cookie', 'ml_session=' + cookie)
  const csrf = request.headers.get('x-csrf-token')
  if (csrf) headers.set('X-CSRF-Token', csrf)
  let body: ArrayBuffer | undefined
  if (post) {
    const type = request.headers.get('content-type')
    if (type) headers.set('Content-Type', type)
    const limit = (path === 'dicom/convert' ? 61 : /(^report\/transcribe$|\/analysis$)/.test(path) ? 21 : 0.125) * 1024 ** 2
    const length = request.headers.get('content-length')
    if (length === null || !/^\d+$/.test(length)) return error('A content length is required.', 411)
    if (Number(length) > limit) return error('The request is too large.', 413)
    try {
      body = await request.arrayBuffer()
    } catch {
      return error('The request could not be read.', 400)
    }
    if (body.byteLength > limit) return error('The request is too large.', 413)
  }
  const fullRag = process.env.MEDLUMINA_FULL_RAG === '1'
  const workspace = fullRag ? 'http://127.0.0.1:8004/' : 'http://127.0.0.1:8091/workspace/'
  const timeout = AbortSignal.timeout(fullRag && path === 'session/ask' ? 120_000 : 70_000)
  try {
    const upstream = await fetch(workspace + path + request.nextUrl.search, {
      method: request.method, headers, body, redirect: 'error', cache: 'no-store',
      signal: AbortSignal.any([request.signal, timeout]),
    })
    if (upstream.status >= 500 && upstream.status !== 503) return error('The workspace request failed.', 502)
    const output = new Headers({ 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff' })
    for (const name of ['content-type', 'content-disposition', 'retry-after']) {
      const value = upstream.headers.get(name)
      if (value) output.set(name, value)
    }
    for (const value of upstream.headers.getSetCookie()) output.append('Set-Cookie', value)
    return new Response(upstream.body, { status: upstream.status, headers: output })
  } catch {
    return error(timeout.aborted ? 'The workspace request timed out.' : 'The workspace backend is unavailable.', timeout.aborted ? 504 : 503)
  }
}

export const GET = proxy
export const POST = proxy
