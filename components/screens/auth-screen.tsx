'use client'

import { useState, type FormEvent } from 'react'
import { AlertTriangle, Loader2, LogOut, ShieldCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { BrandLogo } from '@/components/brand-logo'
import { useAuth } from '@/lib/auth-context'
import { cn } from '@/lib/utils'

const PASSWORD_MIN = 10

type Mode = 'signin' | 'signup'

function Field({
  label,
  hint,
  children,
}: {
  label: string
  hint?: string
  children: React.ReactNode
}) {
  return (
    <label className="block space-y-1.5">
      <span className="text-sm font-medium text-foreground">{label}</span>
      {children}
      {hint && <span className="block text-xs text-muted-foreground">{hint}</span>}
    </label>
  )
}

export function AuthScreen() {
  const { signIn, signUpPatient, backendUnreachable } = useAuth()
  const [mode, setMode] = useState<Mode>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function validate(): string | null {
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return 'Please enter a valid email address.'
    if (mode === 'signin') return password ? null : 'Please enter your password.'
    if (password.length < PASSWORD_MIN) return `Your password needs at least ${PASSWORD_MIN} characters.`
    return null
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const problem = validate()
    if (problem) {
      setError(problem)
      return
    }
    setBusy(true)
    setError(null)
    try {
      if (mode === 'signin') {
        await signIn(email.trim(), password)
      } else {
        await signUpPatient(email.trim(), password, fullName.trim())
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-md space-y-6">
        <div className="flex justify-center">
          <BrandLogo />
        </div>

        <Card>
          <CardContent className="space-y-5 p-6">
            <div className="grid grid-cols-2 gap-1 rounded-xl bg-muted p-1" role="tablist">
              {(['signin', 'signup'] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="tab"
                  aria-selected={mode === m}
                  onClick={() => {
                    setMode(m)
                    setError(null)
                  }}
                  className={cn(
                    'rounded-lg py-2 text-sm font-semibold transition-colors',
                    mode === m ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
                  )}
                >
                  {m === 'signin' ? 'Sign in' : 'Create account'}
                </button>
              ))}
            </div>

            {backendUnreachable && (
              <div className="flex gap-2 rounded-xl border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                <span>
                  Can&apos;t reach the MedLumina server. Make sure module4_api.py is running, then reload this page.
                </span>
              </div>
            )}

            <form onSubmit={onSubmit} className="space-y-4" noValidate>
              {mode === 'signup' && (
                <Field label="Full name (optional)">
                  <Input
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    autoComplete="name"
                    maxLength={200}
                  />
                </Field>
              )}

              <Field label="Email">
                <Input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete={mode === 'signin' ? 'username' : 'email'}
                  inputMode="email"
                />
              </Field>

              <Field
                label="Password"
                hint={mode === 'signup' ? `At least ${PASSWORD_MIN} characters. A few random words works well.` : undefined}
              >
                <Input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
                />
              </Field>

              {error && (
                <p role="alert" className="rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                  {error}
                </p>
              )}

              <Button type="submit" className="h-11 w-full text-sm" disabled={busy}>
                {busy && <Loader2 className="size-4 animate-spin" />}
                {mode === 'signin' ? 'Sign in' : 'Create account'}
              </Button>
            </form>
          </CardContent>
        </Card>

        <p className="flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground">
          <ShieldCheck className="size-3.5" />
          Your reports and images are visible only to your own account.
        </p>
      </div>
    </div>
  )
}

// Admin accounts have no screen in the web app yet; they are managed on the server.
export function AdminNoticeScreen() {
  const { user, signOut } = useAuth()
  return (
    <div className="flex min-h-dvh items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-md space-y-6">
        <div className="flex justify-center">
          <BrandLogo />
        </div>
        <Card>
          <CardContent className="space-y-4 p-6">
            <p className="font-semibold">
              Administrator account{user?.display_id ? ` · ${user.display_id}` : ''}
            </p>
            <p className="text-sm leading-relaxed text-muted-foreground">
              Administrator accounts are managed on the server; there is no admin screen in the web app yet. Sign in
              with a normal account to use MedLumina.
            </p>
            <Button variant="outline" className="h-10 w-full" onClick={() => void signOut()}>
              <LogOut className="size-4" />
              Sign out
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
