'use client'

import { useRef, useState, useEffect, type FormEvent } from 'react'
import {
  UploadCloud,
  FileText,
  Pill,
  Stethoscope,
  X,
  Plus,
  ImageIcon,
  Loader2,
  Sparkles,
  CheckCircle2,
  ScanLine,
  ShieldCheck,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Badge } from '@/components/ui/badge'
import { PageHeader } from './page-header'
import { useToast } from '@/components/ui/toast'
import { useApp, type InputMode } from '@/lib/app-context'
import { ApiError, authorizeDemo, checkHealth, forgetAnalysis, runAnalysis, saveAnalysis, startSession, transcribeReport, type ModelHealth } from '@/lib/api-client'
import { cn } from '@/lib/utils'
import { getDicomToken, normalizeXrayFile } from '@/lib/xray-file'

type UploadPhase = 'idle' | 'converting' | 'ready'

function SectionLabel({
  icon: Icon,
  title,
  optional,
  required,
}: {
  icon: React.ComponentType<{ className?: string }>
  title: string
  optional?: boolean
  required?: boolean
}) {
  return (
    <div className="mb-2.5 flex items-center gap-2">
      <Icon className="size-4 text-primary" />
      <label className="text-sm font-semibold text-foreground">{title}</label>
      {optional && (
        <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
          Optional
        </span>
      )}
      {required && (
        <span className="rounded-full bg-primary/15 px-2 py-0.5 text-[10px] font-medium text-primary">
          Required
        </span>
      )}
    </div>
  )
}

const modeOptions: {
  id: InputMode
  title: string
  description: string
  icon: React.ComponentType<{ className?: string }>
}[] = [
  {
    id: 'xray_report',
    title: 'X-ray + Doctor\u2019s Report',
    description: 'Review the image analysis alongside your report.',
    icon: FileText,
  },
  {
    id: 'xray_only',
    title: 'X-ray Only',
    description: 'Generate a preliminary report from the image.',
    icon: ScanLine,
  },
  {
    id: 'prescription_only',
    title: 'Prescription / Medicines Only',
    description: 'Review a list of the medicines you enter.',
    icon: Pill,
  },
]

export function InputScreen() {
  const { navigate, setSession, session, setInputMode, openSample } = useApp()
  const { toast } = useToast()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const analysisRequest = useRef<AbortController | null>(null)
  const currentPreview = useRef<string | null>(null)
  const mode = session.inputMode
  const isPrescription = mode === 'prescription_only'
  const [phase, setPhase] = useState<UploadPhase>('idle')
  const [dragging, setDragging] = useState(false)
  const [reportText, setReportText] = useState('')
  const [readingReport, setReadingReport] = useState(false)
  const [symptoms, setSymptoms] = useState('')
  const [medicines, setMedicines] = useState<string[]>([])
  const [medInput, setMedInput] = useState('')
  const [analyzing, setAnalyzing] = useState(false)
  const [imageFile, setImageFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [serviceError, setServiceError] = useState<string | null>(null)
  const [health, setHealth] = useState<ModelHealth | null>(null)
  const [needsAccess, setNeedsAccess] = useState(false)
  const [signingIn, setSigningIn] = useState(false)
  const [retry, setRetry] = useState(0)
  const available = health?.ready ?? false
  const maxImageBytes = health?.max_image_bytes ?? 20 * 1024 * 1024
  const maxImageMiB = maxImageBytes / 1024 ** 2

  useEffect(() => {
    const controller = new AbortController()
    checkHealth(controller.signal).then((status) => {
      setHealth(status)
      setNeedsAccess(false)
      setServiceError(status.ready ? null : 'The GPU is starting.')
    }).catch((error: Error) => {
      if (!controller.signal.aborted) {
        setHealth(null)
        setNeedsAccess(error instanceof ApiError && error.code === 'DEMO_ACCESS_REQUIRED')
        setServiceError(error.message)
      }
    })
    return () => controller.abort()
  }, [retry])

  useEffect(() => () => {
    analysisRequest.current?.abort()
    if (currentPreview.current) URL.revokeObjectURL(currentPreview.current)
  }, [])

  const pendingMedicines = medInput.split(',').map((value) => value.trim()).filter(Boolean)
  const canAnalyze = available && (isPrescription
    ? medicines.length > 0 || pendingMedicines.length > 0
    : phase === 'ready' && (mode === 'xray_only' || reportText.trim().length > 0))

  async function unlockDemo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (signingIn) return
    const form = event.currentTarget
    const code = String(new FormData(form).get('code') ?? '').trim()
    form.reset()
    setSigningIn(true)
    setServiceError(null)
    try {
      await authorizeDemo(code)
      setNeedsAccess(false)
      setRetry((value) => value + 1)
    } catch (error) {
      setServiceError(error instanceof Error ? error.message : 'The demo could not sign you in.')
    } finally {
      setSigningIn(false)
    }
  }

  async function handleFile(file: File) {
    if (!available || phase !== 'idle') return
    setPhase('converting')
    setErrorMessage(null)
    try {
      const normalized = await normalizeXrayFile(file)
      if (!normalized.size || normalized.size > maxImageBytes) {
        throw new Error(`The prepared image must be between 1 byte and ${maxImageMiB} MiB.`)
      }
      currentPreview.current = URL.createObjectURL(normalized)
      setPreviewUrl(currentPreview.current)
      setImageFile(normalized)
      setPhase('ready')
    } catch (error) {
      setPhase('idle')
      toast({ title: 'Could not use this file', description: error instanceof Error ? error.message : 'Please select another image.' })
    }
  }

  function removeImage() {
    if (currentPreview.current) URL.revokeObjectURL(currentPreview.current)
    currentPreview.current = null
    setPreviewUrl(null)
    setImageFile(null)
    setPhase('idle')
  }

  function addMedicine() {
    setMedicines((previous) => [...new Set([...previous, ...pendingMedicines])].slice(0, 30))
    setMedInput('')
  }

  async function extractReport(file: File) {
    setReadingReport(true)
    try {
      const result = await transcribeReport(file)
      if (result.found_text) setReportText(result.extracted_text)
      else toast({ title: 'No report text was detected', description: 'Paste your report text to continue.' })
    } catch (error) {
      toast({ title: 'Could not read the report', description: error instanceof Error ? error.message : undefined })
    } finally {
      setReadingReport(false)
    }
  }

  async function analyze() {
    if (!canAnalyze || analysisRequest.current) return
    const controller = new AbortController()
    analysisRequest.current = controller
    setAnalyzing(true)
    setErrorMessage(null)
    const oldCase = session.analysisResult?.case_id
    if (oldCase) void forgetAnalysis(oldCase)
    setSession({ analyzed: false, sample: false, analysisResult: null, analysisError: undefined, reportText: '', medicines: [], symptoms: '' })
    try {
      const result = isPrescription ? null : await runAnalysis(imageFile!, controller.signal)
      if (controller.signal.aborted) return
      const report = mode === 'xray_report' ? reportText.trim() : ''
      const enteredMedicines = [...new Set([...medicines, ...pendingMedicines])].slice(0, 30)
      const visit = await startSession({
        doctor_report: report,
        xray_findings: result && process.env.NEXT_PUBLIC_MEDLUMINA_FULL_RAG !== '1' ? { model_summary: result.summary } : {},
        pending_analysis: process.env.NEXT_PUBLIC_MEDLUMINA_FULL_RAG === '1' && Boolean(result),
        prescribed_medicines: enteredMedicines,
        symptoms: symptoms.trim(),
        patient_code: session.patientCode ?? undefined,
      })
      if (result && imageFile) {
        const saved = await saveAnalysis(visit.session_id, result, imageFile, report, getDicomToken(imageFile))
        if (saved.dicomRetained === false) {
          toast({ title: 'Visit saved without DICOM original', description: saved.dicomMessage ?? undefined })
        }
      }
      if (controller.signal.aborted) return
      setSession({
        sessionId: visit.session_id, patientCode: visit.patient_code, savedReport: null,
        analyzed: true, analysisResult: result, reportText: report,
        medicines: [...new Set([...medicines, ...pendingMedicines])].slice(0, 30), symptoms: symptoms.trim(),
      })
      navigate('report')
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = error instanceof Error ? error.message : 'Analysis failed.'
        setErrorMessage(message)
        setSession({ analysisError: message })
      }
    } finally {
      analysisRequest.current = null
      if (!controller.signal.aborted) setAnalyzing(false)
    }
  }

  // The X-ray upload / preview block, reused for modes A & B and as the
  // optional add-on in mode C.
  const xrayUploader = (
    <>
      <input
        ref={fileInputRef}
        type="file"
        aria-label="Chest X-ray file"
        accept="image/*,application/pdf,application/dicom,.dcm,.dicom"
        className="sr-only"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) handleFile(file)
          e.target.value = ''
        }}
      />

      {phase === 'idle' && (
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            const file = e.dataTransfer.files?.[0]
            if (file) handleFile(file)
          }}
          className={cn(
            'group flex w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-16 text-center transition-all duration-300',
            dragging
              ? 'scale-[1.02] border-primary bg-primary/10'
              : 'border-border bg-card hover:border-primary/50 hover:bg-accent/30',
          )}
        >
          <div
            className={cn(
              'flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary transition-transform duration-300',
              dragging ? 'scale-110' : 'group-hover:scale-105',
            )}
          >
            <UploadCloud className="size-8" />
          </div>
          <p className="mt-5 text-base font-semibold text-foreground">
            {dragging ? 'Drop to upload' : 'Drag & drop your X-ray here'}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            or click to browse — JPEG, PNG, WebP, HEIC, DICOM or PDF, up to {maxImageMiB} MiB
          </p>
          <span className="mt-4 inline-flex items-center gap-1.5 rounded-full border border-border bg-background/50 px-3 py-1 text-xs font-medium text-muted-foreground">
            <ShieldCheck className="size-3.5 text-primary" />
            Processed privately for this demo
          </span>
        </button>
      )}

      {phase === 'converting' && (
        <div className="flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-primary/40 bg-card px-6 py-16">
          <div className="flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Loader2 className="size-8 animate-spin" />
          </div>
          <p className="mt-5 text-sm font-semibold text-foreground">
            Preparing your image...
          </p>
        </div>
      )}

      {phase === 'ready' && (
        <Card className="overflow-hidden">
          <div className="relative aspect-square w-full bg-neutral-950">
            {analyzing && !isPrescription && (
              <div role="status" className="absolute inset-0 z-10 grid place-content-center gap-3 rounded-xl bg-background/85 text-center">
                <Loader2 className="mx-auto size-8 animate-spin text-primary" />
                Running the trained model on the GPU
              </div>
            )}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={previewUrl ?? undefined}
              alt="Uploaded chest X-ray preview"
              className="size-full object-contain"
            />
            {!analyzing && (
              <Badge
                variant="success"
                className="absolute left-3 top-3 bg-emerald-500/90 text-white"
              >
                <CheckCircle2 className="size-3.5" />
                Ready
              </Badge>
            )}
          </div>
          <CardContent className="flex items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-foreground">
                {imageFile?.name ?? 'chest-xray.png'}
              </p>
              <p className="text-xs text-muted-foreground">
                {imageFile ? `${(imageFile.size / (1024 * 1024)).toFixed(1)} MB · Ready` : 'Ready'}
              </p>
            </div>
            <Button
              variant="ghost"
              size="icon"
              onClick={removeImage}
              disabled={analyzing}
              aria-label="Remove image"
            >
              <X className="size-4" />
            </Button>
          </CardContent>
        </Card>
      )}
    </>
  )

  // The medicine tag input, used as a promoted primary field in mode C and as
  // an optional field in modes A & B.
  const medicinesField = (
    <div>
      <SectionLabel
        icon={Pill}
        title="Prescribed Medicines"
        optional={!isPrescription}
        required={isPrescription}
      />
      <div className="flex gap-2">
        <Input
          spellCheck={false}
          autoComplete="off"
          maxLength={300}
          value={medInput}
          onChange={(e) => setMedInput(e.target.value)}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.nativeEvent.isComposing &&
              e.keyCode !== 229
            ) {
              e.preventDefault()
              addMedicine()
            }
          }}
          placeholder="e.g. Amoxicillin 500mg"
        />
        <Button
          type="button"
          variant="secondary"
          className="h-11 shrink-0 px-4"
          onClick={addMedicine}
        >
          <Plus className="size-4" />
          Add
        </Button>
      </div>
      {medicines.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {medicines.map((med) => (
            <Badge
              key={med}
              variant="secondary"
              className="gap-1.5 py-1.5 pr-1.5 pl-3"
            >
              {med}
              <button
                type="button"
                onClick={() =>
                  setMedicines((prev) => prev.filter((m) => m !== med))
                }
                className="flex size-4 items-center justify-center rounded-full transition-colors hover:bg-foreground/10"
                aria-label={`Remove ${med}`}
              >
                <X className="size-3" />
              </button>
            </Badge>
          ))}
        </div>
      )}
    </div>
  )

  const symptomsField = (
    <div>
      <SectionLabel
        icon={Stethoscope}
        title="Symptoms You're Experiencing"
        optional
      />
      <Textarea
        spellCheck={false}
        maxLength={1000}
        value={symptoms}
        onChange={(e) => setSymptoms(e.target.value)}
        placeholder="e.g. persistent cough, mild fever, tightness in chest..."
        className="min-h-24"
      />
    </div>
  )

  const activeOption = modeOptions.find((o) => o.id === mode)

  return (
    <div>
      <PageHeader
        eyebrow="Step 1"
        title={isPrescription ? 'Upload your prescription' : 'Upload your X-ray'}
        description={
          isPrescription
            ? 'Enter only the medicines you were prescribed. Symptoms are optional.'
            : 'Choose how you want MedLumina to help, then add your details. We\u2019ll explain whatever you provide.'
        }
        showModeSwitcher={false}
      />

      {!available && (
        <Card>
          <CardContent className="space-y-3 p-5">
            <p role="status">{serviceError ?? (needsAccess ? 'Sign in to the hosted demo.' : 'Checking the GPU service…')}</p>
            {needsAccess && (
              <form method="post" onSubmit={unlockDemo} className="space-y-3">
                <p className="text-sm text-muted-foreground">Use only approved, non-sensitive demo materials.</p>
                <label htmlFor="demo-access-code" className="block text-sm font-medium">Demo access code</label>
                <Input id="demo-access-code" name="code" type="password" maxLength={128} required autoComplete="off" />
                <Button type="submit" disabled={signingIn}>{signingIn ? 'Signing in…' : 'Unlock live demo'}</Button>
              </form>
            )}
            <div className="flex gap-3">
              {!needsAccess && (
                <Button variant="outline" onClick={() => setRetry((value) => value + 1)}>Retry connection</Button>
              )}
              <Button onClick={openSample}>View fictional sample</Button>
            </div>
          </CardContent>
        </Card>
      )}

      {available && <fieldset disabled={analyzing || phase === 'converting'} className="min-w-0">

      {health?.demo_only && (
        <p className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
          Use approved, non-sensitive demo files and text only. This site sends them through Vercel to the cluster.
        </p>
      )}

      {session.patientCode && <p className="mb-4 text-sm text-muted-foreground">Adding a visit to {session.patientCode}</p>}
      {/* Input mode selector */}
      <div className="mb-8">
        <p className="mb-3 text-sm font-semibold text-foreground">
          What do you have to explain?
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {modeOptions.map((opt) => {
            const Icon = opt.icon
            const active = mode === opt.id
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => {
                  if (active) return
                  removeImage()
                  setErrorMessage(null)
                  setReportText('')
                  setSymptoms('')
                  setMedicines([])
                  setMedInput('')
                  setInputMode(opt.id)
                }}
                aria-pressed={active}
                className={cn(
                  'flex flex-col items-start gap-2 rounded-2xl border-2 p-4 text-left transition-all duration-200',
                  active
                    ? 'border-primary bg-primary/5 shadow-[0_4px_16px_-8px_var(--color-primary)]'
                    : 'border-border bg-card hover:border-primary/40 hover:bg-accent/30',
                )}
              >
                <span
                  className={cn(
                    'flex size-10 items-center justify-center rounded-xl',
                    active
                      ? 'bg-primary text-primary-foreground'
                      : 'bg-primary/10 text-primary',
                  )}
                >
                  <Icon className="size-5" />
                </span>
                <span className="text-sm font-semibold text-foreground">
                  {opt.title}
                </span>
                <span className="text-xs leading-relaxed text-muted-foreground">
                  {opt.description}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left / primary column */}
        <div className="lg:col-span-5">
          <div className="space-y-6 lg:sticky lg:top-8">
            {isPrescription ? medicinesField : (
              <>
                <SectionLabel icon={ImageIcon} title="X-ray Image" required />
                {xrayUploader}
              </>
            )}
          </div>
        </div>

        {/* Right / details column */}
        <div className="space-y-6 lg:col-span-7">
          {mode === 'xray_report' && (
            <div>
              <SectionLabel icon={FileText} title="Doctor's Report" required />
              <Textarea
                spellCheck={false}
                maxLength={12000}
                aria-label="Doctor’s report"
                value={reportText}
                onChange={(e) => setReportText(e.target.value)}
                placeholder="Paste or type the text from your radiology report here..."
                className="min-h-32"
              />
              <p className="mt-1.5 text-xs text-muted-foreground">
                Upload a PDF (first five pages) or an image of printed English text. Review the extracted text before analyzing.
              </p>
              <label className="mt-3 block text-sm">
                {readingReport ? 'Reading report…' : 'Upload report file'}
                <input className="mt-2 block" type="file" aria-label="Upload report file" accept="application/pdf,image/png,image/jpeg,image/webp"
                  disabled={readingReport} onChange={(event) => {
                    const file = event.target.files?.[0]
                    if (file) void extractReport(file)
                    event.target.value = ''
                  }} />
              </label>
            </div>
          )}

          {mode === 'xray_only' && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/5 p-4">
              <ScanLine className="mt-0.5 size-4 shrink-0 text-amber-400" />
              <p className="text-xs leading-relaxed text-muted-foreground">
                No doctor&apos;s report needed for this mode — MedLumina will
                generate a preliminary report from the image alone. It must be
                confirmed by a doctor.
              </p>
            </div>
          )}

          {/* Medicines are optional here for A/B; in C they live in the primary
              column above. */}
          {!isPrescription && medicinesField}

          {symptomsField}

          <div className="sticky bottom-20 lg:bottom-6">
            {errorMessage && (
              <div role="alert" className="mb-3 rounded-xl border border-red-500/30 bg-red-500/5 p-3 text-sm text-red-400">
                {errorMessage}
              </div>
            )}
            <Button
              className="h-13 w-full py-3.5 text-base shadow-[0_8px_30px_-8px_var(--color-primary)]"
              disabled={!canAnalyze || analyzing}
              onClick={analyze}
            >
              {analyzing ? (
                <>
                  <Loader2 className="size-5 animate-spin" />
                  {isPrescription
                    ? 'Analyzing your prescription...'
                    : 'Analyzing your X-ray...'}
                </>
              ) : (
                <>
                  <Sparkles className="size-5" />
                  {isPrescription ? 'Review entered medicines' : 'Analyze X-ray'}
                </>
              )}
            </Button>
            {!canAnalyze && (
              <p className="mt-2 text-center text-xs text-muted-foreground">
                {isPrescription
                  ? 'Add at least one prescribed medicine to enable analysis.'
                  : 'Add an X-ray image to enable analysis.'}
              </p>
            )}
          </div>
        </div>
      </div>

      </fieldset>}

      {available && activeOption && (
        <p className="sr-only">Selected input mode: {activeOption.title}</p>
      )}
    </div>
  )
}
