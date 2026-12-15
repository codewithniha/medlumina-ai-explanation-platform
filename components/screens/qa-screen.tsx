'use client'

import { useEffect, useRef, useState } from 'react'
import { Activity, ArrowRight, Copy, Loader2, Send, Sparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { PageHeader } from './page-header'
import { useApp } from '@/lib/app-context'
import { useToast } from '@/components/ui/toast'
import { askQuestion, askVisitQuestion, checkWorkspaceHealth, getSessionHistory, RecordApiError, updateExplanationLevel } from '@/lib/api-client'
import { mockReport } from '@/lib/mock-data'
import { cn } from '@/lib/utils'

type Turn = {
  question: string
  answer?: string
  error?: string
  comparison?: boolean
  evidence?: string[]
  version?: number | null
}

const fullRag = process.env.NEXT_PUBLIC_MEDLUMINA_FULL_RAG === '1'
const providerMessages = {
  checking: 'Checking the chat connection…',
  paused: 'Hosted Q&A needs an approved, authenticated connection to MedGemma.',
  unreachable: 'The workspace could not be reached. Check the connection to try again.',
  unconfirmed: 'MedGemma did not respond to the status check.',
  ready: null,
}

export function QAScreen() {
  const { session, stepEyebrow, navigate } = useApp()
  const { toast } = useToast()
  const [input, setInput] = useState('')
  const [detailed, setDetailed] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([])
  const [pending, setPending] = useState(false)
  const [providerStatus, setProviderStatus] = useState<keyof typeof providerMessages>('checking')
  const [providerCheck, setProviderCheck] = useState(0)
  const request = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const result = session.analysisResult
  const usesHostedChat = fullRag && !session.sample
  const providerMessage = usesHostedChat ? providerMessages[providerStatus] : null
  // An approved provider may answer even if its health endpoint is unavailable.
  const chatPaused = usesHostedChat && providerStatus !== 'ready' && providerStatus !== 'unconfirmed'
  const suggested = result ? [
    'What does the X-ray show?',
    ...result.findings.filter((row) => row.probability !== null).slice(0, 3).map((row) => `What did the model say about ${row.name}?`),
    ...(session.reportText || session.savedReport ? ['Show the current report'] : []),
    ...(session.sessionId ? ['What is pneumonia?', 'Compare my previous visits'] : []),
  ] : session.sample ? ['Summarize the fictional sample'] :
    session.savedReport ? ['Show the current report', 'Compare my previous visits'] : ['Can you explain my medicines?']

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (!usesHostedChat) return
    let active = true
    void checkWorkspaceHealth().then(health => {
      if (!active) return
      if (health.status !== 'ok') setProviderStatus('unreachable')
      else if (!health.hosted_processing_approved) {
        setProviderStatus('paused')
      } else if (!health.medgemma_reachable) {
        setProviderStatus('unconfirmed')
      } else setProviderStatus('ready')
    })
    return () => { active = false }
  }, [usesHostedChat, providerCheck])
  useEffect(() => {
    let active = true
    if (session.sessionId) {
      void getSessionHistory(session.sessionId).then(({ turns }) => {
        if (active) setTurns((current) => current.length ? current : turns.map(turn => ({
          question: turn.question, answer: turn.answer, comparison: turn.classification === 'TREND_COMPARISON',
        })))
      }).catch(() => {})
    }
    return () => { active = false }
  }, [session.sessionId])
  useEffect(() => {
    if (turns.length) bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [turns])

  function refreshProviderStatus() {
    setProviderStatus('checking')
    setProviderCheck(previous => previous + 1)
  }

  async function copyAnswer(answer: string) {
    try {
      await navigator.clipboard.writeText(answer)
      toast({ title: 'Answer copied' })
    } catch {
      toast({ title: 'Clipboard unavailable', description: 'Select the answer to copy its text.' })
    }
  }

  async function send(question: string) {
    question = question.trim()
    if (!question || request.current || chatPaused) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setInput('')
    setTurns((previous) => [...previous, { question }])
    try {
      let answer: string
      let comparison = false
      let evidence: string[] | undefined
      let version: number | null | undefined
      if (session.sample) {
        answer = question === suggested[0] ? mockReport.plainSummary : 'Sample Q&A illustrates the chat interface.'
      } else if (session.sessionId) {
        await updateExplanationLevel(session.sessionId, detailed ? 'detailed' : 'simple')
        const response = await askVisitQuestion(session.sessionId, question)
        answer = response.answer
        evidence = response.retrieved_session_chunks
        version = response.report_version
        comparison = response.classification === 'TREND_COMPARISON'
      } else if (!fullRag) {
        answer = (await askQuestion({
          case_id: result?.case_id, question, report: session.reportText, medicines: session.medicines, detailed,
        }, controller.signal)).answer
      } else {
        throw new Error('Open or save a visit before asking a question.')
      }
      if (!controller.signal.aborted) setTurns(previous => [...previous.slice(0, -1), { question, answer, comparison, evidence, version }])
    } catch (error) {
      if (!controller.signal.aborted) {
        setTurns((previous) => [...previous.slice(0, -1), {
          question, error: error instanceof Error ? error.message : 'Unable to answer. Please try again.',
        }])
        if (usesHostedChat && error instanceof RecordApiError && error.status === 503) {
          setInput(question)
          refreshProviderStatus()
        }
      }
    } finally {
      request.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return (
    <div>
      <PageHeader eyebrow={stepEyebrow('qa')} title="Ask Questions"
        description="Ask about this visit’s current report, findings or entered medicines." />
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className={chatPaused ? 'lg:col-span-12' : 'lg:col-span-8'}>
          <CardContent className="p-5">
            <div className="mb-4 flex items-center gap-2 text-sm font-semibold">
              <Activity className="size-4 text-primary" /> MedLumina
            </div>
            {providerMessage && (
              <div className="mb-4 rounded-xl bg-muted/60 p-3 text-sm">
                <p role="status">{providerMessage}</p>
                {providerStatus !== 'checking' && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button type="button" variant="outline" size="sm" onClick={refreshProviderStatus} disabled={pending}>
                      Check connection
                    </Button>
                    {chatPaused && (
                      <Button type="button" variant="ghost" size="sm" onClick={() => navigate('report')}>View AI report</Button>
                    )}
                  </div>
                )}
              </div>
            )}
            <div className={cn('max-h-[55vh] space-y-4 overflow-auto', (!chatPaused || turns.length > 0) && 'min-h-56')} aria-live="polite">
              {!chatPaused && !turns.length && <p className="rounded-xl bg-muted/60 p-4 text-sm">
                {result ? 'Ask what the X-ray shows, ask about a finding, or ask what a medical term means.' : 'Choose a suggested question to get started.'}
              </p>}
              {turns.map((turn, index) => (
                <div key={index} className="space-y-2">
                  <p dir="auto" className="ml-auto w-fit max-w-[85%] break-words rounded-xl bg-primary/15 px-4 py-3 text-sm">{turn.question}</p>
                  {turn.comparison && <span className="text-xs text-muted-foreground">Visit comparison</span>}
                  {(turn.answer || turn.error) && (
                    <p className={cn('max-w-[90%] whitespace-pre-wrap break-words rounded-xl bg-muted/60 px-4 py-3 text-sm',
                      turn.error && 'text-destructive')} dir="auto" role={turn.error ? 'alert' : undefined}>{turn.answer ?? turn.error}</p>
                  )}
                  {turn.evidence && turn.evidence.length > 0 && (
                    <details className="max-w-[90%] rounded-xl border border-border/60 px-4 py-2 text-sm">
                      <summary className="cursor-pointer text-muted-foreground">
                        {turn.version ? 'Evidence · report version ' + turn.version : 'Evidence from your records'}
                      </summary>
                      <ul className="mt-2 space-y-2 whitespace-pre-wrap break-words">
                        {turn.evidence.map((excerpt, i) => <li key={i}>{excerpt}</li>)}
                      </ul>
                    </details>
                  )}
                  {turn.answer && (
                    <Button variant="ghost" size="sm" onClick={() => void copyAnswer(turn.answer!)}>
                      <Copy className="size-3.5" /> Copy answer
                    </Button>
                  )}
                </div>
              ))}
              {pending && <p role="status" className="flex gap-2 text-sm"><Loader2 className="size-4 animate-spin" />Checking session information…</p>}
              <div ref={bottom} />
            </div>
            <form className="mt-4 flex gap-2" onSubmit={(event) => { event.preventDefault(); void send(input) }}>
              <Input spellCheck={false} autoComplete="off" aria-label="Your question"
                placeholder={chatPaused ? 'Chat is unavailable' : 'Ask about this session…'} maxLength={500}
                value={input} disabled={chatPaused} onChange={(event) => setInput(event.target.value)} />
              <Button type="submit" disabled={chatPaused || pending || !input.trim()} aria-label="Send question"><Send className="size-4" /></Button>
            </form>
          </CardContent>
        </Card>
        {!chatPaused && <div className="space-y-4 lg:col-span-4">
          <Card>
            <CardContent className="space-y-2 p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold"><Sparkles className="size-4 text-primary" /> Suggested questions</h2>
              {suggested.map((question) => (
                <Button key={question} variant="outline" className="h-auto w-full justify-start whitespace-normal py-2 text-left"
                  disabled={pending} onClick={() => void send(question)}>{question}</Button>
              ))}
            </CardContent>
          </Card>
          {(result || session.sessionId) && (
            <Card>
              <CardContent className="p-5">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={detailed} onChange={(event) => setDetailed(event.target.checked)} />
                  {fullRag ? 'Use detailed answers' : 'Include more report excerpts'}
                </label>
              </CardContent>
            </Card>
          )}
        </div>}
      </div>
      <Button className="mt-6" variant="outline" onClick={() => navigate('summary')}>View summary <ArrowRight className="size-4" /></Button>
    </div>
  )
}
