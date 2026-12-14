'use client'

import {
  createContext,
  useContext,
  useState,
  useCallback,
  useMemo,
  type ReactNode,
} from 'react'
import { forgetAnalysis } from './api-client'
import type { AnalysisResult } from './analysis-types'

export type ScreenId =
  | 'landing'
  | 'input'
  | 'report'
  | 'visual'
  | 'qa'
  | 'medicine'
  | 'summary'
  | 'records'
  | 'doctor'

// The three ways a patient can use MedLumina.
export type InputMode = 'xray_report' | 'xray_only' | 'prescription_only'

// Which workflow steps exist for each input mode, in order. This powers both
// the sidebar stepper and the progress indicator.
export const modeSteps: Record<InputMode, ScreenId[]> = {
  xray_report: ['input', 'report', 'visual', 'qa', 'summary'],
  xray_only: ['input', 'report', 'visual', 'qa', 'summary'],
  // Prescription-only has no image, so "Visual Explanation" is dropped and the
  // medicine content is folded into step 2 ("Medicine & Condition Insight").
  prescription_only: ['input', 'report', 'qa', 'summary'],
}

import type { VisitView } from './records-client'

export type SessionData = {
  inputMode: InputMode
  reportText: string
  sessionId: string | null
  patientCode: string | null
  savedReport: VisitView['report']
  analysisError?: string
  medicines: string[]
  symptoms: string
  analyzed: boolean
  sample: boolean
  analysisResult: AnalysisResult | null
}

const emptySession: SessionData = {
  inputMode: 'xray_report',
  reportText: '',
  sessionId: null,
  patientCode: null,
  savedReport: null,
  medicines: [],
  symptoms: '',
  analyzed: false,
  sample: false,
  analysisResult: null,
}

type AppContextValue = {
  screen: ScreenId
  navigate: (screen: ScreenId) => void
  session: SessionData
  setSession: (updater: Partial<SessionData>) => void
  setInputMode: (mode: InputMode) => void
  resetSession: () => void
  openSample: () => void
  progress: number
  completedSteps: ScreenId[]
  steps: ScreenId[]
  stepEyebrow: (screen: ScreenId) => string
}

const AppContext = createContext<AppContextValue | null>(null)

export function AppProvider({ children, initialScreen = 'landing' }: { children: ReactNode; initialScreen?: ScreenId }) {
  const [screen, setScreen] = useState<ScreenId>(initialScreen)
  const [session, setSessionState] = useState<SessionData>(emptySession)
  const [visited, setVisited] = useState<Set<ScreenId>>(new Set())

  const navigate = useCallback((next: ScreenId) => {
    setScreen(next)
    if (next === 'input') setSessionState((previous) => previous.sample ? emptySession : previous)
    setVisited((prev) => {
      if (prev.has(next)) return prev
      const updated = new Set(prev)
      updated.add(next)
      return updated
    })
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }, [])

  const setSession = useCallback((updater: Partial<SessionData>) => {
    setSessionState((prev) => ({ ...prev, ...updater }))
  }, [])

  const releaseAnalysis = useCallback(() => {
    const caseId = session.analysisResult?.case_id
    if (caseId) void forgetAnalysis(caseId)
  }, [session.analysisResult])

  const setInputMode = useCallback((mode: InputMode) => {
    releaseAnalysis()
    setSessionState((prior) => ({ ...emptySession, patientCode: prior.patientCode, inputMode: mode }))
    setVisited(new Set(['input']))
  }, [releaseAnalysis])

  const resetSession = useCallback(() => {
    releaseAnalysis()
    setSessionState(emptySession)
    setVisited(new Set(['input']))
    setScreen('input')
  }, [releaseAnalysis])

  const openSample = useCallback(() => {
    releaseAnalysis()
    setSessionState({ ...emptySession, inputMode: 'xray_only', sample: true })
    setVisited(new Set(['report']))
    setScreen('report')
  }, [releaseAnalysis])

  const steps = useMemo(() => modeSteps[session.inputMode], [session.inputMode])

  const completedSteps = useMemo(
    () => steps.filter((s) => visited.has(s)),
    [steps, visited],
  )

  const progress = useMemo(() => {
    return Math.round((completedSteps.length / steps.length) * 100)
  }, [completedSteps, steps])

  const stepEyebrow = useCallback(
    (target: ScreenId) => {
      const idx = steps.indexOf(target)
      if (idx === -1) return ''
      return `Step ${idx + 1} of ${steps.length}`
    },
    [steps],
  )

  return (
    <AppContext.Provider
      value={{
        screen,
        navigate,
        session,
        setSession,
        setInputMode,
        resetSession,
        openSample,
        progress,
        completedSteps,
        steps,
        stepEyebrow,
      }}
    >
      {children}
    </AppContext.Provider>
  )
}

export function useApp() {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useApp must be used within AppProvider')
  return ctx
}
