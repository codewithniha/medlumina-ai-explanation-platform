'use client'

import { useEffect, useState } from 'react'
import {
  ScanEye,
  Lightbulb,
  Stethoscope,
  ClipboardList,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  ChevronDown,
  Activity,
  Gauge,
  ShieldCheck,
  ShieldAlert,
  Pill,
  Sparkles,
  FileCheck2,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { ConfidenceRing } from '@/components/confidence-ring'
import { PageHeader } from './page-header'
import { RealMedicineItem } from './medicine-screen'
import { useApp } from '@/lib/app-context'
import { mockReport, reportTimeline } from '@/lib/mock-data'
import { statusLabels, type AnalysisResult, type Performance } from '@/lib/analysis-types'
import { getPerformance, summarizeReport } from '@/lib/api-client'
import { cn } from '@/lib/utils'

function StatCard({
  icon: Icon,
  label,
  value,
  tone = 'default',
}: {
  icon: React.ComponentType<{ className?: string }>
  label: string
  value: string
  tone?: 'default' | 'warning' | 'success'
}) {
  const toneClasses = {
    default: 'bg-primary/10 text-primary',
    warning: 'bg-amber-500/15 text-amber-400',
    success: 'bg-emerald-500/15 text-emerald-400',
  }[tone]
  return (
    <Card>
      <CardContent className="flex items-center gap-3 p-4">
        <div
          className={cn(
            'flex size-10 shrink-0 items-center justify-center rounded-xl',
            toneClasses,
          )}
        >
          <Icon className="size-5" />
        </div>
        <div className="min-w-0">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            {label}
          </p>
          <p className="truncate text-sm font-bold text-foreground">{value}</p>
        </div>
      </CardContent>
    </Card>
  )
}

function FindingRow({
  region,
  detail,
  status,
  tags,
  defaultOpen,
}: {
  region: string
  detail: string
  status: 'attention' | 'normal'
  tags: string[]
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(!!defaultOpen)
  const attention = status === 'attention'
  return (
    <div
      className={cn(
        'overflow-hidden rounded-xl border transition-colors',
        attention
          ? 'border-amber-500/30 bg-amber-500/5'
          : 'border-border bg-secondary/30',
      )}
    >
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-3 px-4 py-3.5 text-left"
      >
        {attention ? (
          <AlertTriangle className="size-5 shrink-0 text-amber-400" />
        ) : (
          <CheckCircle2 className="size-5 shrink-0 text-primary" />
        )}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-foreground">{region}</p>
        </div>
        <Badge variant={attention ? 'warning' : 'success'}>
          {attention ? 'Needs attention' : 'Normal'}
        </Badge>
        <ChevronDown
          className={cn(
            'size-4 shrink-0 text-muted-foreground transition-transform duration-300',
            open && 'rotate-180',
          )}
        />
      </button>
      <div
        className={cn(
          'grid transition-all duration-300 ease-out',
          open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0',
        )}
      >
        <div className="overflow-hidden">
          <div className="px-4 pb-4 pl-12">
            <p className="text-sm leading-relaxed text-muted-foreground">
              {detail}
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {tags.map((t) => (
                <span
                  key={t}
                  className="rounded-md bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
                >
                  {t}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

// Mode C: Medicine & Condition Insight — no image, so medicines are the primary
// analysis. The "possible condition inferred from medicines" feature is
// currently PAUSED by the supervisor pending a decision on whether
// inferring a diagnosis purely from a medicine list is methodologically
// sound -- this screen must not show a fabricated confidence number or
// invented reasoning for that while it's on hold, even as a demo.
function PrescriptionInsight() {
  const { navigate, stepEyebrow, session } = useApp()
  const medicines = session.medicines

  return (
    <div>
      <PageHeader
        eyebrow={stepEyebrow('report')}
        title="Entered medicines"
        description="Here are the medicines you entered for this session."
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Medicines */}
        <div className="space-y-4 lg:col-span-7">
          <div className="flex items-center gap-2">
            <Pill className="size-5 text-primary" />
            <h2 className="text-base font-bold text-foreground">
              Your prescribed medicines
            </h2>
            <Badge variant="secondary" className="ml-1">
              {medicines.length}
            </Badge>
          </div>
          {medicines.length > 0 ? (
            medicines.map((name) => <RealMedicineItem key={name} name={name} />)
          ) : (
            <div className="rounded-xl border border-border bg-muted/30 p-5 text-sm text-muted-foreground">
              No medicines were entered for this session.
            </div>
          )}
        </div>

        <Card className="lg:col-span-5">
          <CardContent className="p-6">
            <h2 className="font-semibold">Medicine explanations unavailable</h2>
            <p className="mt-2 text-sm text-muted-foreground">This demo has no verified medicine reference. The list contains the names you entered.</p>
          </CardContent>
        </Card>
      </div>

      <div className="mt-8 flex flex-col gap-3 sm:flex-row">
        <Button className="h-12 px-6 text-base" onClick={() => navigate('qa')}>
          <Sparkles className="size-4" />
          Ask a Question
          <ArrowRight className="size-4" />
        </Button>
        <Button
          variant="outline"
          className="h-12 px-6 text-base"
          onClick={() => navigate('summary')}
        >
          View full summary
        </Button>
      </div>
    </div>
  )
}

function SampleReport() {
  const { navigate, stepEyebrow } = useApp()
  const report = mockReport
  const isReportMode = false

  return (
    <div>
      <PageHeader
        eyebrow={stepEyebrow('report')}
        title={isReportMode ? 'Your Report, Explained' : 'Your AI-Generated Report'}
        description={
          isReportMode
            ? 'Your doctor\u2019s findings, confirmed against the image and translated into plain language.'
            : 'A preliminary reading generated from your X-ray image, followed by a plain-language summary of what it means for you.'
        }
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Main column */}
        <div className="space-y-6 lg:col-span-8">
          {/* Hero summary */}
          <Card className="overflow-hidden">
            <div className="bg-gradient-to-br from-primary/10 via-card to-card">
              <CardContent className="flex flex-col items-center gap-6 p-6 sm:flex-row sm:items-center">
                <ConfidenceRing value={report.confidence} />
                <div className="flex-1 text-center sm:text-left">
                  <div className="flex flex-wrap justify-center gap-2 sm:justify-start">
                    <Badge variant="warning">
                      <Stethoscope className="size-3.5" />
                      {report.severity} finding
                    </Badge>
                    <Badge variant="secondary">
                      {isReportMode ? 'From your report' : 'Chest X-ray · PA view'}
                    </Badge>
                  </div>
                  <h2 className="mt-3 text-xl font-bold text-foreground text-balance">
                    {report.diagnosis}
                  </h2>
                  <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                    {isReportMode
                      ? `This ${report.confidence}% is the match confidence between the image and your doctor\u2019s report — the diagnosis comes from your doctor, not the model.`
                      : `The AI is ${report.confidence}% confident in this reading. A confidence score reflects how clearly the pattern appears — it is not a diagnosis and should be confirmed by your doctor.`}
                  </p>
                </div>
              </CardContent>
            </div>
          </Card>

          {/* Mode B: strengthened disclaimer that this is model-generated. */}
          {!isReportMode && (
            <Card className="border-amber-500/25 bg-amber-500/5">
              <CardContent className="flex gap-3 p-5">
                <ShieldAlert className="mt-0.5 size-5 shrink-0 text-amber-400" />
                <div>
                  <p className="text-sm font-semibold text-foreground">
                    Model-generated from the image alone
                  </p>
                  <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
                    No physician report was provided, so this entire report was
                    generated by the model from your X-ray image only. It is a
                    preliminary explanation, not a diagnosis, and must be
                    reviewed and confirmed by a qualified doctor.
                  </p>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Mode A: confirmation that findings come from the doctor's report. */}
          {isReportMode && (
            <Card className="border-primary/25 bg-primary/5">
              <CardContent className="flex gap-3 p-5">
                <FileCheck2 className="mt-0.5 size-5 shrink-0 text-primary" />
                <div>
                  <p className="text-sm font-semibold text-foreground">
                    Confirmed from your doctor&apos;s report
                  </p>
                  <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
                    The findings below are taken from the report you provided
                    and matched to the image — we&apos;ve simply rewritten them
                    in plain language, not re-diagnosed from scratch.
                  </p>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Findings */}
          <div>
            <div className="mb-3 flex items-center gap-2">
              <ClipboardList className="size-5 text-primary" />
              <h3 className="text-base font-bold text-foreground">Findings</h3>
              <span className="text-sm text-muted-foreground">
                ({report.findings.length})
              </span>
            </div>
            <div className="space-y-2.5">
              {report.findings.map((f, i) => (
                <FindingRow
                  key={f.region}
                  region={f.region}
                  detail={f.detail}
                  status={f.status}
                  tags={f.tags}
                  defaultOpen={i === 0}
                />
              ))}
            </div>
          </div>

          {/* Impression */}
          <Card>
            <CardContent className="p-5">
              <div className="mb-2 flex items-center gap-2">
                <Stethoscope className="size-5 text-primary" />
                <h3 className="text-base font-bold text-foreground">
                  Clinical impression
                </h3>
              </div>
              <p className="text-[15px] leading-relaxed text-foreground/90">
                {report.impression}
              </p>
            </CardContent>
          </Card>

          {/* Plain summary */}
          <Card className="border-primary/25 bg-primary/5">
            <CardContent className="p-5">
              <div className="mb-2 flex items-center gap-2">
                <Lightbulb className="size-5 text-primary" />
                <h3 className="text-base font-bold text-foreground">
                  What this means for you
                </h3>
              </div>
              <p className="text-base leading-relaxed text-foreground/90 text-pretty">
                {report.plainSummary}
              </p>
            </CardContent>
          </Card>
        </div>

        {/* Sidebar column */}
        <div className="space-y-4 lg:col-span-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-1">
            <StatCard
              icon={Gauge}
              label={isReportMode ? 'Match confidence' : 'Confidence'}
              value={`${report.confidence}% high`}
            />
            <StatCard
              icon={Activity}
              label="Severity"
              value={report.severity}
              tone="warning"
            />
            <StatCard
              icon={ShieldCheck}
              label="Complications"
              value="None detected"
              tone="success"
            />
            <StatCard
              icon={ClipboardList}
              label="Regions reviewed"
              value={`${report.findings.length} areas`}
            />
          </div>

          {/* Analysis timeline */}
          <Card>
            <CardContent className="p-5">
              <h3 className="mb-4 text-sm font-bold text-foreground">
                Analysis timeline
              </h3>
              <ol className="relative space-y-4 border-l border-border pl-5">
                {reportTimeline.map((t) => (
                  <li key={t.label} className="relative">
                    <span className="absolute -left-[27px] top-0.5 flex size-4 items-center justify-center rounded-full border-2 border-primary bg-background">
                      <span className="size-1.5 rounded-full bg-primary" />
                    </span>
                    <p className="text-sm font-semibold text-foreground">
                      {t.label}
                    </p>
                    <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                      {t.detail}
                    </p>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="mt-8 flex flex-col gap-3 sm:flex-row">
        <Button
          className="h-12 px-6 text-base"
          onClick={() => navigate('visual')}
        >
          <ScanEye className="size-4" />
          View Visual Explanation
          <ArrowRight className="size-4" />
        </Button>
        <Button
          variant="outline"
          className="h-12 px-6 text-base"
          onClick={() => navigate('qa')}
        >
          Ask a Question
        </Button>
      </div>
    </div>
  )
}

function EnteredReport({ report }: { report: string }) {
  const [terms, setTerms] = useState<Awaited<ReturnType<typeof summarizeReport>>['terms'] | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    summarizeReport(report, controller.signal).then(({ terms: entries }) => setTerms(entries)).catch(() => {
      if (!controller.signal.aborted) setError(true)
    })
    return () => controller.abort()
  }, [report])

  return (
    <Card>
      <CardContent className="space-y-3 p-5">
        <h3 className="font-semibold">Doctor’s report as entered</h3>
        <p className="whitespace-pre-wrap break-words text-sm">{report}</p>
        <h4 className="text-sm font-semibold">Terms recognized in your report</h4>
        {terms?.length ? (
          <dl className="space-y-3 text-sm">
            {terms.map((term) => (
              <div key={term.name}>
                <dt className="font-semibold">{term.name} <span className="font-normal text-muted-foreground">· {term.status}</span></dt>
                <dd className="text-muted-foreground">Meaning of the term: {term.meaning}.</dd>
                <dd className="break-words">“{term.excerpt}”</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p role="status" className="text-sm text-muted-foreground">
            {error ? 'Term explanation unavailable.' : terms ? 'No terms in the supported glossary were recognized.' : 'Reading report terms…'}
          </p>
        )}
      </CardContent>
    </Card>
  )
}

function SavedReport({ report }: { report: NonNullable<ReturnType<typeof useApp>['session']['savedReport']> }) {
  return (
    <Card><CardContent className="space-y-2 p-5">
      <h3 className="font-semibold">{report.structured.review_approved ? 'Doctor-approved report' :
        report.source === 'doctor_edit' ? 'Doctor-reviewed report' : 'Saved preliminary report'}</h3>
      <p className="text-xs text-muted-foreground">Version {report.version_no}</p>
      <p className="whitespace-pre-wrap text-sm">{report.report_text}</p>
    </CardContent></Card>
  )
}

function LiveReport({ result }: { result: AnalysisResult }) {
  const { navigate, stepEyebrow, session } = useApp()
  const [performance, setPerformance] = useState<Performance | null>(null)
  const [performanceError, setPerformanceError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    getPerformance(controller.signal).then(setPerformance).catch(() => {
      if (!controller.signal.aborted) setPerformanceError(true)
    })
    return () => controller.abort()
  }, [])

  const flagged = result.findings.filter((finding) => finding.status === 'present')
  const calibrated = result.findings.filter((finding) => finding.probability !== null)
  const possible = calibrated.filter((finding) => finding.status === 'possible')
  const ordered = [...calibrated, ...result.findings.filter((finding) => finding.probability === null)]

  return (
    <div>
      <PageHeader eyebrow={stepEyebrow('report')} title="Your AI Image Analysis"
        description={result.limitations} />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-8">
          <Card className="bg-gradient-to-br from-primary/10 via-card to-card">
            <CardContent className="space-y-3 p-6">
              <Badge variant="secondary">{result.model}</Badge>
              <h2 className="text-xl font-bold">
                {flagged.length ? flagged.map((finding) => finding.name).join(', ') : 'No supported finding flagged'}
              </h2>
              <p className="text-sm leading-relaxed text-muted-foreground">{result.summary}</p>
            </CardContent>
          </Card>
          {session.savedReport?.source === 'doctor_edit' && <SavedReport report={session.savedReport} />}
          {session.reportText && <EnteredReport report={session.reportText} />}
          <div>
            <h3 className="mb-3 flex items-center gap-2 font-bold">
              <ClipboardList className="size-5 text-primary" /> Model findings
            </h3>
            <div className="space-y-2.5">
              {ordered.map((finding) => (
                <details key={finding.id} className="rounded-xl border border-border bg-card p-4">
                  <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">
                      {finding.name}
                      {finding.probability !== null && (
                        <span className="ml-2 text-sm font-normal text-muted-foreground">
                          {(finding.probability * 100).toFixed(1)}% calibrated
                        </span>
                      )}
                    </span>
                    <Badge variant={finding.status === 'present' || finding.status === 'possible' ? 'warning' : 'secondary'}>
                      {statusLabels[finding.status]}
                    </Badge>
                  </summary>
                  <p className="mt-3 text-sm text-muted-foreground">{finding.reason}</p>
                  {finding.present_threshold !== null && finding.possible_threshold !== null && (
                    <p className="mt-1 text-sm text-muted-foreground">
                      Lower threshold {(finding.possible_threshold * 100).toFixed(1)}% · Reporting threshold {(finding.present_threshold * 100).toFixed(1)}%
                    </p>
                  )}
                  <p className="mt-1 text-xs text-muted-foreground">
                    Frozen BioViL-T prompt cosine similarity · Positive {finding.prompt_similarity.positive.toFixed(3)} · Negative {finding.prompt_similarity.negative.toFixed(3)}
                  </p>
                </details>
              ))}
            </div>
          </div>
        </div>
        <div className="space-y-4 lg:col-span-4">
          <StatCard icon={ShieldCheck} label="Calibrated findings" value={`${calibrated.length} of ${result.findings.length}`} />
          <StatCard icon={Activity} label="Uncertain findings" value={String(possible.length)} tone="warning" />
          <StatCard icon={Gauge} label="Unsupported findings" value={String(result.findings.length - calibrated.length)} />
          <Card>
            <CardContent className="space-y-2 p-5 text-sm">
              <h3 className="font-semibold">Held-out model performance</h3>
              {performance ? (
                <>
                  <p>{performance.test_images.toLocaleString('en-US')} test images</p>
                  <p>Macro AUROC {performance.macro_auroc.toFixed(3)}</p>
                  <p>Macro AUPRC {performance.macro_auprc.toFixed(3)}</p>
                  <p>Macro Brier score {performance.macro_brier.toFixed(3)}</p>
                  <p>Decisive coverage {(performance.coverage * 100).toFixed(1)}%</p>
                  <p className="text-xs text-muted-foreground">Ranking metrics use findings with both classes. Labels were derived from historical reports.</p>
                </>
              ) : <p role="status">{performanceError ? 'Performance data unavailable.' : 'Loading performance…'}</p>}
            </CardContent>
          </Card>
        </div>
      </div>
      <div className="mt-8 flex flex-col gap-3 sm:flex-row">
        <Button className="h-12 gap-2 px-6" onClick={() => navigate('visual')}><ScanEye className="size-4" />View Visual Explanation</Button>
        <Button variant="outline" className="h-12 px-6" onClick={() => navigate('qa')}>Ask a Question</Button>
      </div>
    </div>
  )
}

export function ReportScreen() {
  const { session, navigate } = useApp()
  if (session.sample) return <SampleReport />
  if (session.analysisResult) return <LiveReport result={session.analysisResult} />
  if (session.savedReport) return (
    <div className="space-y-4">
      <PageHeader title="Your saved report" description="Live model results are temporarily unavailable." />
      <SavedReport report={session.savedReport} />
      <Button onClick={() => navigate('qa')}>Ask about this report</Button>
    </div>
  )
  return <PrescriptionInsight />
}
