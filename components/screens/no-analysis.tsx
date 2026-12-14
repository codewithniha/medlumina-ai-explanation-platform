'use client'

import { ScanSearch } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { useApp } from '@/lib/app-context'

// Shown instead of any report / visual content when no real analysis exists
// for the session (the user opened this step directly, or the upload failed).
// Never show sample data in its place: a made-up report looks like a real one.
export function NoAnalysis({ what }: { what: string }) {
  const { navigate, session } = useApp()
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="flex flex-col items-center gap-4 p-8 text-center">
        <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
          <ScanSearch className="size-6" />
        </div>
        <div>
          <h2 className="text-lg font-bold text-foreground">No analysis yet</h2>
          <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
            {what} appears here once an X-ray has been analysed.
            {session.analysisError ? ` The last attempt failed: ${session.analysisError}` : ''}
          </p>
        </div>
        <Button onClick={() => navigate('input')}>Go to upload</Button>
      </CardContent>
    </Card>
  )
}
