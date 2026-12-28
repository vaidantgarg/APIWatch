import { Activity, ArrowRight, CircleAlert, Plus } from 'lucide-react'
import type { FormEvent, ReactNode } from 'react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { displayLabel, request, session } from './api'

export function Brand() {
  return <div className="brand"><span><Activity size={23} /></span>APIWatch</div>
}

export function PageHeading({ title, subtitle, actions }: {
  title: string; subtitle: string; actions?: ReactNode
}) {
  return <header className="page-heading">
    <div><h1>{title}</h1><p>{subtitle}</p></div>
    {actions && <div className="actions">{actions}</div>}
  </header>
}

export function AddMonitorLink() {
  return <Link className="button primary" to="/monitors/new"><Plus size={18} /> Add monitor</Link>
}

export function Status({ value }: { value: string }) {
  return <span className={`badge badge-${value.toLowerCase()}`}><i />{displayLabel(value)}</span>
}

export function Feedback({ loading, error, retry }: { loading?: boolean; error?: string; retry?: () => void }) {
  if (loading) return <div className="feedback" role="status">Loading…</div>
  if (!error) return null
  return <div className="feedback error" role="alert">
    <CircleAlert size={18} /><span>{error}</span>
    {retry && <button className="button secondary" type="button" onClick={retry}>Retry</button>}
  </div>
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><Activity size={24} /><h3>{title}</h3><div>{children}</div></div>
}

export function AuthLayout({ children }: { children: ReactNode }) {
  return <main className="auth-page">
    <div className="auth-brand"><Brand /></div>
    <section className="auth-panel">{children}</section>
  </main>
}

export function AuthPage({ register, message }: { register: boolean; message?: string }) {
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const navigate = useNavigate()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    setError('')
    setPending(true)
    try {
      if (register) {
        await request('/auth/register', { method: 'POST', body: JSON.stringify(fields) })
      }
      const token = await request<{ access_token: string }>('/auth/login', {
        method: 'POST', body: JSON.stringify({ email: fields.email, password: fields.password }),
      })
      session.set(token.access_token)
      navigate('/', { replace: true })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Authentication failed.')
    } finally {
      setPending(false)
    }
  }

  return <AuthLayout>
      <h1>{register ? 'Create your account' : 'Sign in to APIWatch'}</h1>
      <p>{register ? 'Keep your API health and incidents in one place.' : 'Open your monitoring dashboard.'}</p>
      {message && <div className="feedback success auth-notice" role="status">{message}</div>}
      <form className="stack" onSubmit={submit}>
        {register && <label><span className="required-label">Full name</span><input name="name" autoComplete="name" required maxLength={100} /></label>}
        <label><span className="required-label">Email</span><input type="email" name="email" autoComplete="email" required /></label>
        <label><span className="required-label">Password</span><input type="password" name="password" required minLength={register ? 12 : 1}
          maxLength={128} autoComplete={register ? 'new-password' : 'current-password'} />
          {register && <small>Use at least 12 characters.</small>}
        </label>
        {!register && <Link className="forgot-link" to="/forgot-password">Forgot password?</Link>}
        {!register && <Link to="/verify-email">Verify or claim account</Link>}
      <Feedback error={error} />
        <button className="button primary" disabled={pending}>
          {pending ? 'Please wait…' : register ? 'Create account' : 'Sign in'}<ArrowRight size={17} />
        </button>
      </form>
      <p className="auth-switch">{register ? 'Already have an account?' : 'New to APIWatch?'}{' '}
        <Link to={register ? '/login' : '/register'}>{register ? 'Sign in' : 'Create an account'}</Link>
      </p>
  </AuthLayout>
}
