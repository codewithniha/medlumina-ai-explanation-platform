'use client'

import { AppProvider, useApp } from '@/lib/app-context'
import { ToastProvider } from '@/components/ui/toast'
import { AppShell } from '@/components/app-shell'
import { LandingScreen } from '@/components/screens/landing-screen'
import { InputScreen } from '@/components/screens/input-screen'
import { ReportScreen } from '@/components/screens/report-screen'
import { VisualScreen } from '@/components/screens/visual-screen'
import { QAScreen } from '@/components/screens/qa-screen'
import { MedicineScreen } from '@/components/screens/medicine-screen'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/screens/page-header'
import { SummaryScreen } from '@/components/screens/summary-screen'

function WorkflowScreen() {
  const { screen, session, navigate } = useApp()
  if (screen !== 'input' && !session.sample && !session.analyzed) {
    return (
      <>
        <PageHeader title="Start an analysis" description="Complete the input step to open your results." />
        <Button onClick={() => navigate('input')}>Go to input</Button>
      </>
    )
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

  // The landing page is a standalone marketing homepage with no app chrome.
  if (screen === 'landing') {
    return <LandingScreen />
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

export default function Page() {
  return (
    <ToastProvider>
      <AppProvider>
        <Router />
      </AppProvider>
    </ToastProvider>
  )
}
