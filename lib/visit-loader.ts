import type { AnalysisResult } from './analysis-types'
import type { InputMode } from './app-context'
import { fetchVisitFile, getVisit, runAnalysis, type VisitView } from './api-client'

export type LoadedVisit = {
  view: VisitView
  analysisResult: AnalysisResult | null
  inputMode: InputMode
}

export async function loadVisitForDisplay(sessionId: string): Promise<LoadedVisit> {
  const view = await getVisit(sessionId)
  if (!view.report || !view.files.xray) {
    return { view, analysisResult: null, inputMode: 'prescription_only' }
  }
  const source = await fetchVisitFile(sessionId)
  const analysisResult = await runAnalysis(source, AbortSignal.timeout(45000))
  return {
    view, analysisResult,
    inputMode: view.report.structured.mode === 'image_and_report' ? 'xray_report' : 'xray_only',
  }
}
