import type { AnalysisResult, Explanation, Performance } from './analysis-types'

async function request<T>(route: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/${route}`, { cache: 'no-store', ...options })
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    throw new Error(data?.error ?? 'MedLumina could not complete the request.')
  }
  return data as T
}

function post<T>(route: string, payload: unknown, signal?: AbortSignal) {
  return request<T>(route, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function checkHealth(signal?: AbortSignal) {
  return request<{ ready: boolean }>('health', { signal })
}

export function runAnalysis(image: File, signal: AbortSignal) {
  return request<AnalysisResult>('analyze', {
    method: 'POST', body: image, signal,
    headers: { 'Content-Type': 'application/octet-stream' },
  })
}

export function explainFinding(
  caseId: string, finding: string, method: 'classifier' | 'phrase',
  polarity: 'positive' | 'negative', verify: boolean, signal: AbortSignal,
) {
  return post<Explanation>('explain', { case_id: caseId, finding, method, polarity, verify }, signal)
}

export function askQuestion(payload: {
  case_id?: string
  question: string
  report: string
  medicines: string[]
  detailed: boolean
}, signal: AbortSignal) {
  return post<{ answer: string }>('ask', payload, signal)
}

export function forgetAnalysis(case_id: string) {
  return post('forget', { case_id }).catch(() => {})
}

export function getPerformance(signal: AbortSignal) {
  return request<Performance>('performance', { signal })
}

export function summarizeReport(report: string, signal: AbortSignal) {
  return post<{ terms: { name: string; meaning: string; excerpt: string; status: string }[] }>(
    'summarize-report', { report }, signal,
  )
}
