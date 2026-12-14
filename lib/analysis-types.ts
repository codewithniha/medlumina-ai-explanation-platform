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

export type AnalysisFinding = {
  status?: FindingStatus
  positive_prob?: number
  probability?: number
  method?: string
  ctr?: number | null
  source_sentence?: string
  region_count?: number | null
  localized?: boolean | null
  // Circle positions, in pixels of the model's square-padded X-ray (side = canvas_px).
  // Sent by Niha's Module 5 once she adds them; older results do not have them.
  regions?: AnalysisRegion[] | null
  canvas_px?: number | null
  // Set by a doctor edit
  doctor_status?: 'confirmed' | 'added'
}

export type AnalysisRegion = {
  center_xy: [number, number]
  radius_px: number
  bbox_xyxy?: [number, number, number, number] | null
  peak_activation?: number | null
  area_px?: number | null
}

export type QualifiedNotShown = {
  disease: string
  probability: number
}

export type SavedAnalysis = {
  mode: 'image_only' | 'image_and_report'
  diseases_visualized: string[]
  diseases_qualified_not_shown: QualifiedNotShown[]
  findings: Record<string, AnalysisFinding>
  report_text: string
  annotated_image_base64: string | null
  comparison_image_base64: string | null
  note?: string
}
