export type FindingStatus = 'present' | 'possible' | 'not_detected' | 'not_assessed'

export const statusLabels: Record<FindingStatus, string> = {
  present: 'Flagged',
  possible: 'Uncertain · abstained',
  not_detected: 'Below threshold',
  not_assessed: 'Unsupported · abstained',
}

export type Finding = {
  id: string
  name: string
  status: FindingStatus
  reason: string
  probability: number | null
  present_threshold: number | null
  possible_threshold: number | null
  prompt_similarity: { positive: number; negative: number }
}

export type AnalysisResult = {
  case_id: string
  model: string
  findings: Finding[]
  summary: string
  limitations: string
  image: string
  elapsed_ms: number
}

export type Explanation = {
  overlay: string | null
  regions: { center_xy: [number, number]; radius_px: number }[]
  verification: { targeted_logit_drop: number; random_logit_drop: number } | null
  elapsed_ms: number
}

export type Performance = {
  test_images: number
  macro_auroc: number
  macro_auprc: number
  macro_brier: number
  coverage: number
  faithfulness: Record<string, { cases: number; targeted_logit_drop: number; random_logit_drop: number }>
}
