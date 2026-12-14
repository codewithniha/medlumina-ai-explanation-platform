import 'server-only'
import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto'
import type { NextRequest } from 'next/server'

export const SESSION_COOKIE = '__Host-medlumina-demo'
export const SESSION_SECONDS = 8 * 60 * 60
export const DEMO_CODE_PATTERN = /^[A-Za-z0-9_-]{32,128}$/
export const CASE_ID_PATTERN = /^[A-Za-z0-9_-]{32}$/

function sign(secret: string, purpose: string, value: string) {
  return createHmac('sha256', secret).update(purpose).update('\0').update(value).digest('hex')
}

export function sessionSigningKey(token: string, demoCode: string) {
  return sign(token, 'demo session key', demoCode)
}

function verify(secret: string, purpose: string, value: string, signature: string) {
  if (!/^[a-f0-9]{64}$/.test(signature)) return false
  return timingSafeEqual(Buffer.from(sign(secret, purpose, value), 'hex'), Buffer.from(signature, 'hex'))
}

export function matchesDemoCode(secret: string, code: string) {
  const digest = (value: string) => createHash('sha256').update(value).digest()
  return timingSafeEqual(digest(secret), digest(code))
}

export function createSession(secret: string) {
  const id = randomBytes(24).toString('base64url')
  const expiration = Math.floor(Date.now() / 1000) + SESSION_SECONDS
  const session = `${id}.${expiration}`
  return `${session}.${sign(secret, 'session', session)}`
}

export function readSession(request: NextRequest, secret: string) {
  const cookie = request.cookies.get(SESSION_COOKIE)?.value ?? ''
  const parts = /^([A-Za-z0-9_-]{32})\.(\d{10})\.([a-f0-9]{64})$/.exec(cookie)
  if (!parts) return null
  const [, id, expiration, signature] = parts
  if (Number(expiration) <= Math.floor(Date.now() / 1000)) return null
  return verify(secret, 'session', `${id}.${expiration}`, signature) ? id : null
}

export function signCase(secret: string, sessionId: string, caseId: string) {
  return `${caseId}.${sign(secret, 'case', `${sessionId}.${caseId}`)}`
}

export function readCase(secret: string, sessionId: string, reference: string) {
  const parts = /^([A-Za-z0-9_-]{32})\.([a-f0-9]{64})$/.exec(reference)
  if (!parts) return null
  const [, id, signature] = parts
  return verify(secret, 'case', `${sessionId}.${id}`, signature) ? id : null
}
