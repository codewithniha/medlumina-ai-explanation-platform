'use client'

import { useRef } from 'react'

import {
  Copy,
  Lightbulb,
  ScanEye,
  Pill,
  RotateCcw,
  Printer,
  Activity,
  ShieldCheck,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { PageHeader } from './page-header'
import { BrandLogo } from '@/components/brand-logo'
import { useToast } from '@/components/ui/toast'
import { useApp } from '@/lib/app-context'

function SummaryBlock({
  icon: Icon,
  title,
  children,
}: {
  icon: React.ComponentType<{ className?: string }>
  title: string
  children: React.ReactNode
}) {
  return (
    <div className="flex gap-4 border-b border-border py-5 last:border-0">
      <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
        <Icon className="size-5" />
      </div>
      <div className="flex-1">
        <p className="font-semibold text-foreground">{title}</p>
        <div className="mt-1 text-sm leading-relaxed text-muted-foreground text-pretty">
          {children}
        </div>
      </div>
    </div>
  )
}

export function SummaryScreen() {
  const { toast } = useToast()
  const documentRef = useRef<HTMLDivElement>(null)
  const { resetSession, session, stepEyebrow, navigate } = useApp()
  const isPrescription = session.inputMode === 'prescription_only'

  const result = session.analysisResult
  const date = new Date(session.savedReport?.created_at ?? Date.now()).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' })
  const headerCards = [
    { label: 'Input type', value: isPrescription ? 'Medicine list' : 'Chest X-ray' },
    { label: 'Medicines', value: `${session.medicines.length} items` },
    ...(result ? [
      { label: 'Flagged findings', value: String(result.findings.filter((row) => row.status === 'present').length) },
      { label: 'Abstentions', value: String(result.findings.filter((row) => ['possible', 'not_assessed'].includes(row.status)).length) },
    ] : []),
  ]

  async function copySummary() {
    const text = documentRef.current?.innerText.trim()
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      toast({ title: 'Summary copied' })
    } catch {
      toast({ title: 'Clipboard unavailable', description: 'Select the summary text to copy it.' })
    }
  }

  return (
    <div className="mx-auto max-w-4xl">
      <div className="print:hidden">
        <PageHeader
          eyebrow={stepEyebrow('summary')}
          title="Your summary"
          description="Review the inputs and findings from this session."
        />
      </div>

      {/* Printable document */}
      <div ref={documentRef} className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm print:border-0 print:shadow-none">
        {/* Document header */}
        <div className="border-b border-border bg-gradient-to-br from-primary/10 to-transparent px-6 py-6 sm:px-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <BrandLogo showTagline={!isPrescription} />
              <p className="mt-3 text-lg font-bold text-foreground">
                Patient Summary Report
              </p>
              <p className="text-xs text-muted-foreground">
                {isPrescription
                  ? 'Medicines entered for this session'
                  : 'Plain-language explanation of your chest X-ray'}
              </p>
            </div>
            <div className="text-right text-xs text-muted-foreground">
              <p>
                <span className="font-medium text-foreground">Date:</span>{' '}
                {date}
              </p>
              {session.patientCode && <p>Record code {session.patientCode}</p>}
              <Badge variant="warning" className="mt-2">
                {session.sample ? 'Fictional sample' : 'Research demo'}
              </Badge>
            </div>
          </div>

          <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {headerCards.map((item) => (
              <div
                key={item.label}
                className="rounded-xl border border-border bg-background/60 p-3"
              >
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  {item.label}
                </p>
                <p className="mt-1 text-sm font-semibold text-foreground">
                  {item.value}
                </p>
              </div>
            ))}
          </div>
        </div>

        <div className="px-6 py-1 sm:px-8">
          {session.savedReport && (
            <SummaryBlock icon={ScanEye} title={session.savedReport.structured.review_approved ? 'Doctor-approved report' :
              session.savedReport.source === 'doctor_edit' ? 'Doctor-reviewed report' : 'Saved preliminary report'}>
              <p className="text-xs">Version {session.savedReport.version_no}</p>
              <p className="whitespace-pre-wrap break-words">{session.savedReport.report_text}</p>
            </SummaryBlock>
          )}
          <SummaryBlock icon={Lightbulb} title={isPrescription ? 'Medicine information' : 'AI image analysis summary'}>
            {session.sample ? 'This is a fictional sample session.' : result?.summary ?? (isPrescription ? 'Review the medicines and symptoms entered for this visit.' : 'Live model results are temporarily unavailable.')}
          </SummaryBlock>
          {session.reportText && (
            <SummaryBlock icon={ScanEye} title="Doctor’s report as entered">
              <p className="whitespace-pre-wrap break-words">{session.reportText}</p>
            </SummaryBlock>
          )}

          <SummaryBlock icon={Pill} title="Medicine overview">
            {session.medicines.length > 0 ? (
              <ul className="space-y-1.5">
                {session.medicines.map((name) => (
                  <li key={name} className="flex gap-2">
                    <Activity className="mt-0.5 size-3.5 shrink-0 text-primary" />
                    <span className="font-medium text-foreground">{name}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p>No medicines were entered for this session.</p>
            )}
          </SummaryBlock>

          <SummaryBlock icon={ShieldCheck} title="Important note">
            This summary is designed to help you understand your report. It is
            not a diagnosis and does not replace advice from your doctor. Please
            review it together with your healthcare provider.
          </SummaryBlock>
        </div>
      </div>

      {/* Actions */}
      <div className="mt-6 flex flex-col gap-3 sm:flex-row print:hidden">
        {session.sessionId && <Button variant="outline" onClick={() => navigate("records")}>My Records</Button>}
        {(session.sample || session.analyzed) && <>
          <Button variant="outline" className="gap-2" onClick={() => window.print()}>
            <Printer className="size-4" /> {session.sample ? 'Print fictional sample' : 'Print or save as PDF'}
          </Button>
          <Button variant="outline" className="gap-2" onClick={() => void copySummary()}>
            <Copy className="size-4" /> Copy summary
          </Button>
        </>}
        <Button
          variant="ghost"
          className="gap-2 sm:ml-auto"
          onClick={() => {
            resetSession()
            toast({ title: 'New session started' })
          }}
        >
          <RotateCcw className="size-4" />
          Start new session
        </Button>
      </div>

    </div>
  )
}
