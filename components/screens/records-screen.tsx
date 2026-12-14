'use client'

import { useEffect, useState } from 'react'
import { ArrowLeft, Download, FileText, FolderOpen, Loader2, MessagesSquare, Plus, Share2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { PageHeader } from './page-header'
import { useToast } from '@/components/ui/toast'
import { useApp } from '@/lib/app-context'
import { useAuth } from '@/lib/auth-context'
import { Input } from '@/components/ui/input'
import {
  downloadDicom, getReviewAccess, listRecords, listVisits, setReviewAccess,
  type RecordSummary, type ReviewGrant, type VisitListItem,
} from '@/lib/api-client'
import { loadVisitForDisplay } from '@/lib/visit-loader'

function when(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function label(name: string): string {
  return name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

function VisitSharing({ sessionId }: { sessionId: string }) {
  const [grants, setGrants] = useState<ReviewGrant[] | null>(null)
  const [code, setCode] = useState('')
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    getReviewAccess(sessionId).then(setGrants).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : 'Could not load sharing access.')
    })
  }, [sessionId])

  async function update(doctorCode: string, allow: boolean) {
    setPending(true)
    setError('')
    setMessage('')
    try {
      setGrants(await setReviewAccess(sessionId, doctorCode, allow))
      if (allow) setCode('')
      setMessage(allow ? 'Visit shared.' : 'Doctor access revoked.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update sharing access.')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="w-full space-y-3 border-t border-border pt-3">
      <p className="text-sm text-muted-foreground">A verified doctor can view this visit’s report and rendered images and save a correction. You can revoke access here.</p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); void update(code, true) }}>
        <label className="text-sm">Doctor account code
          <Input className="mt-1" value={code} maxLength={16} placeholder="DR-XXXXXX" onChange={(event) => setCode(event.target.value)} />
        </label>
        <Button type="submit" disabled={pending || !grants || !code.trim()}>Share visit</Button>
      </form>
      {grants?.map((grant) => (
        <div className="flex flex-wrap items-center gap-2 text-sm" key={grant.doctor_code}>
          <span>{grant.full_name} ({grant.doctor_code})</span>
          <Button variant="outline" size="sm" disabled={pending} onClick={() => void update(grant.doctor_code, false)}>Revoke access</Button>
        </div>
      ))}
      {message && <p role="status" className="text-sm">{message}</p>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </div>
  )
}
export function RecordsScreen() {
  const { setSession, navigate } = useApp()
  const { user } = useAuth()
  const [sharing, setSharing] = useState<string | null>(null)
  const { toast } = useToast()
  const [records, setRecords] = useState<RecordSummary[] | null>(null)
  const [openRecord, setOpenRecord] = useState<RecordSummary | null>(null)
  const [visits, setVisits] = useState<VisitListItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [opening, setOpening] = useState<string | null>(null)

  useEffect(() => {
    listRecords()
      .then(setRecords)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load your records.'))
  }, [])

  function chooseRecord(r: RecordSummary) {
    setSharing(null)
    setOpenRecord(r)
    setVisits(null)
    setError(null)
    listVisits(r.patient_code)
      .then(setVisits)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load this record.'))
  }

  async function saveDicom(v: VisitListItem, kind: 'original' | 'deidentified') {
    try {
      await downloadDicom(v.session_id, kind)
    } catch (e) {
      toast({
        title: kind === 'original' ? 'Could not download the DICOM file' : 'Could not export the de-identified copy',
        description: e instanceof Error ? e.message : 'Unknown error.',
      })
    }
  }

  async function openVisit(v: VisitListItem) {
    if (!openRecord) return
    setOpening(v.session_id)
    try {
      const loaded = await loadVisitForDisplay(v.session_id)
      setSession({
        sessionId: v.session_id,
        patientCode: openRecord.patient_code,
        inputMode: loaded.inputMode,
        analyzed: true,
        analysisResult: loaded.analysisResult,
        sample: false,
        reportText: loaded.view.report?.structured.entered_report ?? '',
        savedReport: loaded.view.report ?? null,
        medicines: loaded.view.medicines ?? [],
        symptoms: loaded.view.symptoms ?? '',
      })
      navigate(loaded.view.report ? 'report' : 'qa')
    } catch (e) {
      toast({
        title: 'Could not open this visit',
        description: e instanceof Error ? e.message : 'Unknown error.',
      })
    } finally {
      setOpening(null)
    }
  }

  function newVisitInRecord(r: RecordSummary) {
    setSession({ patientCode: r.patient_code, sessionId: null, analyzed: false, analysisResult: null, savedReport: null })
    toast({
      title: `New visit in ${r.name || r.patient_code}`,
      description: 'Upload as usual — it will be added to this record so visits can be compared over time.',
    })
    navigate('input')
  }

  return (
    <div>
      <PageHeader
        eyebrow="Your account"
        title="My Records"
        description="Open a saved report or share an individual visit with a verified doctor."
        showModeSwitcher={false}
      />

      {error && (
        <p role="alert" className="mb-4 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      {!openRecord && (
        <>
          {records === null && !error && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> Loading your records…
            </div>
          )}
          {records !== null && records.length === 0 && (
            <Card>
              <CardContent className="space-y-3 p-6">
                <p className="font-medium">No saved records yet</p>
                <p className="text-sm text-muted-foreground">
                  Upload an X-ray and run the analysis — it is saved to your account automatically.
                </p>
                <Button className="h-10" onClick={() => navigate('input')}>
                  Upload an X-ray
                </Button>
              </CardContent>
            </Card>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            {records?.map((r) => (
              <Card key={r.patient_code}>
                <CardContent className="space-y-3 p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{r.name || 'Record'}</p>
                      <p className="font-mono text-xs text-muted-foreground">{r.patient_code}</p>
                    </div>
                    <Badge variant="muted">
                      {r.visit_count} visit{r.visit_count === 1 ? '' : 's'}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">Last visit: {when(r.last_visit_at)}</p>
                  <div className="flex flex-wrap gap-2">
                    <Button className="h-9" onClick={() => chooseRecord(r)}>
                      <FolderOpen className="size-4" />
                      Open
                    </Button>
                    <Button variant="outline" className="h-9" onClick={() => newVisitInRecord(r)}>
                      <Plus className="size-4" />
                      New visit
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}

      {openRecord && (
        <div className="space-y-4">
          <Button variant="ghost" className="h-9 px-2" onClick={() => { setOpenRecord(null); setVisits(null) }}>
            <ArrowLeft className="size-4" />
            All records
          </Button>
          <div>
            <p className="font-semibold">{openRecord.name || 'Record'}</p>
            <p className="font-mono text-xs text-muted-foreground">{openRecord.patient_code}</p>
          </div>
          {visits === null && !error && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> Loading visits…
            </div>
          )}
          <div className="space-y-3">
            {visits?.map((v) => (
              <Card key={v.session_id}>
                <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <div className="min-w-0 space-y-1.5">
                    <p className="text-sm font-medium">{when(v.created_at)}</p>
                    <div className="flex flex-wrap gap-1.5">
                      {v.review_approved && <Badge variant="secondary">Doctor approved</Badge>}
                      {v.has_report ? (
                        v.diseases_visualized.length > 0 ? (
                          v.diseases_visualized.map((d) => (
                            <Badge key={d}>{label(d)}</Badge>
                          ))
                        ) : (
                          <Badge variant="muted">No findings flagged</Badge>
                        )
                      ) : (
                        <Badge variant="muted">Questions only — no saved report</Badge>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                  {user?.role === 'patient' && v.has_report && (
                    <Button variant="ghost" className="h-9" aria-expanded={sharing === v.session_id}
                      onClick={() => setSharing(sharing === v.session_id ? null : v.session_id)}>
                      <Share2 className="size-4" /> Share with doctor
                    </Button>
                  )}
                  {v.has_dicom && (
                    <>
                      <Button variant="ghost" className="h-9" onClick={() => void saveDicom(v, 'original')}
                        title="The original DICOM file exactly as uploaded. It contains the details stored in the file.">
                        <Download className="size-4" />
                        Original DICOM
                      </Button>
                      <Button variant="ghost" className="h-9" onClick={() => void saveDicom(v, 'deidentified')}
                        title="Exports a copy with identifying metadata removed. Check the image for embedded text.">
                        <Download className="size-4" />
                        De-identified copy
                      </Button>
                    </>
                  )}
                  <Button
                    variant="outline"
                    className="h-9"
                    disabled={opening === v.session_id}
                    onClick={() => void openVisit(v)}
                  >
                    {opening === v.session_id ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : v.has_report ? (
                      <FileText className="size-4" />
                    ) : (
                      <MessagesSquare className="size-4" />
                    )}
                    {v.has_report ? 'Open report' : 'Open chat'}
                  </Button>
                  </div>
                  {sharing === v.session_id && <VisitSharing sessionId={v.session_id} />}
                </CardContent>
              </Card>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
