'use client'

import { AuthProvider, useAuth } from '@/lib/auth-context'
import { AuthScreen, AdminNoticeScreen } from '@/components/screens/auth-screen'
import { NoAnalysis } from '@/components/screens/no-analysis'
import { RecordsScreen } from '@/components/screens/records-screen'
import { DoctorScreen } from '@/components/screens/doctor-screen'
import { Loader2 } from 'lucide-react'
import { AppProvider, useApp } from '@/lib/app-context'
import { ToastProvider } from '@/components/ui/toast'
import { AppShell } from '@/components/app-shell'
import { LandingScreen } from '@/components/screens/landing-screen'
import { InputScreen } from '@/components/screens/input-screen'
import { ReportScreen } from '@/components/screens/report-screen'
import { VisualScreen } from '@/components/screens/visual-screen'
import { QAScreen } from '@/components/screens/qa-screen'
import { MedicineScreen } from '@/components/screens/medicine-screen'
import { PageHeader } from '@/components/screens/page-header'
import { SummaryScreen } from '@/components/screens/summary-screen'

function WorkflowScreen() {
  const { screen, session } = useApp()
  const { user } = useAuth()
  if (screen === 'records') return <RecordsScreen />
  if (screen === 'doctor') {
    if (user?.role === 'doctor' && user.status === 'verified') return <DoctorScreen />
    return <PageHeader title="Doctor review" description="A verified doctor account is required." />
  }
  if (screen !== 'input' && !session.sample && !session.analyzed) {
    return <NoAnalysis what="Your saved results" />
  }
  switch (screen) {
    case 'input':
      return <InputScreen />
    case 'report':
      return <ReportScreen />
    case 'visual':
      return <VisualScreen />
    case 'qa':
      return <QAScreen />
    case 'medicine':
      return <MedicineScreen />
    case 'summary':
      return <SummaryScreen />
    default:
      return <InputScreen />
  }
}

function Router() {
  const { screen, session } = useApp()
  const { status, user } = useAuth()

  // The landing page is a standalone marketing homepage with no app chrome.
  if (screen === 'landing') {
    return <LandingScreen />
  }

  if (!session.sample) {
    if (status === 'loading') {
      return <div className="flex min-h-dvh items-center justify-center"><Loader2 aria-label="Loading" className="animate-spin" /></div>
    }
    if (status !== 'authenticated' || !user) return <AuthScreen />
    if (user.role === 'admin') return <AdminNoticeScreen />
  }

  return (
    <AppShell>
      {session.sample && (
        <p className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-300">
          Fictional sample · For illustration only
        </p>
      )}
      <WorkflowScreen />
    </AppShell>
  )
}

function AccountWorkspace() {
  const { user } = useAuth()
  return <AppProvider key={user?.user_id ?? 'guest'} initialScreen={user ? 'input' : 'landing'}><Router /></AppProvider>
}

export default function Page() {
  return (
    <ToastProvider>
      <AuthProvider><AccountWorkspace /></AuthProvider>
    </ToastProvider>
  )
}
