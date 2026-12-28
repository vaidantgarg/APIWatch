import { ArrowLeft, KeyRound, UserRound } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { request, session, useResource } from './api'
import { AuthLayout, Feedback, PageHeading } from './ui'

interface Account {
  id: number
  name: string
  email_verified_at: string | null
  email: string
}

function failureMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

function BackToSignIn() {
  return <Link to="/login" className="back-link auth-back"><ArrowLeft size={16} /> Back to sign in</Link>
}

function PasswordFields({ current = false }: { current?: boolean }) {
  const [visible, setVisible] = useState(false)
  const helpId = useId()
  const inputType = visible ? 'text' : 'password'
  return <>
    {current && <label><span className="required-label">Current password</span><input name="current_password" type={inputType} autoComplete="current-password" maxLength={128} required />
    </label>}
    <div className="password-field">
      <label><span className="required-label">New password</span><input name="password" type={inputType} autoComplete="new-password" aria-describedby={helpId}
          minLength={12} maxLength={128} required />
      </label>
      <small id={helpId}>Use at least 12 characters.</small>
    </div>
    <label><span className="required-label">Confirm new password</span><input name="confirmation" type={inputType} autoComplete="new-password" minLength={12} maxLength={128} required />
    </label>
    <label className="show-password"><input type="checkbox" checked={visible}
      onChange={(event) => setVisible(event.target.checked)} /> Show passwords</label>
  </>
}

function usePasswordForm(endpoint: string, successMessage: string, token?: string) {
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const { confirmation, ...fields } = Object.fromEntries(new FormData(event.currentTarget))
    if (fields.password !== confirmation) {
      setError('The new passwords do not match.')
      return
    }
    setError('')
    setPending(true)
    try {
      await request(endpoint, { method: 'POST', body: JSON.stringify({ ...fields, token }) })
      session.set(null, successMessage)
      navigate('/login', { replace: true })
    } catch (error) {
      setError(failureMessage(error))
    } finally {
      setPending(false)
    }
  }

  return { submit, error, pending }
}

export function ForgotPasswordPage() {
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const email = new FormData(event.currentTarget).get('email')
    setError('')
    setMessage('')
    setPending(true)
    try {
      const result = await request<{ message: string }>('/auth/forgot-password', {
        method: 'POST', body: JSON.stringify({ email }),
      })
      setMessage(result.message)
    } catch (error) {
      setError(failureMessage(error))
    } finally {
      setPending(false)
    }
  }

  return <AuthLayout>
    <BackToSignIn />
    <h1>Forgot your password?</h1>
    <p>Enter the email address you use for APIWatch.</p>
    {message ? <div className="feedback success auth-notice" role="status">{message}</div>
      : <form className="stack" onSubmit={submit}>
        <label><span className="required-label">Email</span><input name="email" type="email" autoComplete="email" required /></label>
        <Feedback error={error} />
        <button className="button primary" disabled={pending}>{pending ? 'Sending…' : 'Send reset link'}</button>
      </form>}
  </AuthLayout>
}

export function ResetPasswordPage() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '')
  useEffect(() => {
    if (token) window.history.replaceState(window.history.state, '', window.location.pathname)
  }, [token])
  const { submit, error, pending } = usePasswordForm(
    '/auth/reset-password', 'Password reset. Sign in with your new password.', token,
  )
  const hasToken = /^[A-Za-z0-9_-]{43}$/.test(token)

  return <AuthLayout>
    <BackToSignIn />
    <h1>Reset your password</h1>
    {hasToken ? <>
      <p>Choose a new password for your account.</p>
      <form className="stack" onSubmit={submit}>
        <PasswordFields />
        <Feedback error={error} />
        <button className="button primary" disabled={pending}>{pending ? 'Resetting…' : 'Reset password'}</button>
      </form>
    </> : <p>Open the reset link from your email to continue.</p>}
    {(!hasToken || error) && <p className="auth-switch"><Link to="/forgot-password">Request a new reset link</Link></p>}
  </AuthLayout>
}

function ProfileDetails({ account }: { account: Account }) {
  const [savedName, setSavedName] = useState(account.name)
  const [name, setName] = useState(account.name)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [pending, setPending] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSaved(false)
    setPending(true)
    try {
      const updated = await request<Account>('/auth/me', { method: 'PATCH', body: JSON.stringify({ name }) })
      setName(updated.name)
      setSavedName(updated.name)
      setSaved(true)
    } catch (error) {
      setError(failureMessage(error))
    } finally {
      setPending(false)
    }
  }

  return <section className="panel account-panel">
    <h2><UserRound size={19} /> Profile details</h2>
    <form className="stack" onSubmit={submit}>
      <label><span className="required-label">Full name</span><input name="name" autoComplete="name" value={name} required maxLength={100}
        disabled={pending} onChange={(event) => { setName(event.target.value); setSaved(false) }} /></label>
      <label>Account email<input type="email" value={account.email} readOnly />
        <small>Used for sign-in, recovery, and email alerts.</small>
        <small>{account.email_verified_at ? 'Email verified' : <Link to="/verify-email">Verify email for protected monitors</Link>}</small>
      </label>
      <Feedback error={error} />
      {saved && <div className="feedback success" role="status">Profile saved.</div>}
      <button className="button primary" disabled={pending || !name.trim() || name.trim() === savedName}>
        {pending ? 'Saving…' : 'Save profile'}
      </button>
    </form>
  </section>
}

export function ProfilePage() {
  const { data, loading, error, reload } = useResource<Account>('/auth/me')
  const passwordForm = usePasswordForm('/auth/me/password', 'Password changed. Sign in with your new password.')

  return <>
    <PageHeading title="Profile" subtitle="Manage your account details and password." />
    <Feedback loading={loading} error={error} retry={reload} />
    {data && <div className="account-grid">
      <ProfileDetails key={data.id} account={data} />
      <section className="panel account-panel">
        <h2><KeyRound size={19} /> Change password</h2>
        <p>Changing your password signs you out on all devices.</p>
        <form className="stack" onSubmit={passwordForm.submit}>
          <PasswordFields current />
          <Feedback error={passwordForm.error} />
          <button className="button primary" disabled={passwordForm.pending}>
            {passwordForm.pending ? 'Updating…' : 'Update password'}
          </button>
        </form>
      </section>
    </div>}
  </>
}

export function VerificationPage() {
  const [token] = useState(() => {
    const candidate = new URLSearchParams(location.hash.slice(1)).get('token') ?? ''
    return /^[a-zA-Z0-9_-]{43}$/.test(candidate) ? candidate : ''
  })
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (token) history.replaceState(history.state, '', location.pathname)
  }, [token])
  const form = usePasswordForm('/auth/verify-email', 'Email verified. Sign in with your new password.', token)

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await request<{ message: string }>('/auth/request-verification', {
        method: 'POST', body: JSON.stringify({ email: new FormData(event.currentTarget).get('email') }),
      })
      setNotice(result.message)
    } catch (failure) {
      setError(failureMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <AuthLayout>
    <h1>Verify your email</h1>
    {token ? <form className="stack" onSubmit={form.submit}>
      <p>Choose a fresh password to claim this account and sign out all prior sessions.</p>
      <PasswordFields />
      <Feedback error={form.error} />
      <button className="button primary" disabled={form.pending}>Verify email</button>
    </form> : <form className="stack" onSubmit={send}>
      <p>Verification is required for protected monitors. Use the link in your inbox to set a new password.</p>
      <label><span className="required-label">Email</span><input name="email" type="email" autoComplete="email" required /></label>
      <Feedback error={error} />
      {notice && <p role="status">{notice}</p>}
      <button className="button primary" disabled={busy}>Send verification link</button>
    </form>}
    <Link className="back-link" to="/login">Back to sign in</Link>
  </AuthLayout>
}
