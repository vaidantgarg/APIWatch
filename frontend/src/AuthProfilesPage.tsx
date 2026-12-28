import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { request, useResource, type AuthProfile, type Method } from './api'
import { Feedback, PageHeading } from './ui'

const labels = {
  dynamic: 'Dynamic bearer token', oauth2: 'OAuth 2.0 Client Credentials',
  bearer: 'Bearer token', basic: 'Basic authentication', api_key: 'API key',
}
const methods: Method[] = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH']
const path = '/auth-profiles'

function messageFor(error: unknown) {
  return error instanceof Error ? error.message : 'Unable to manage this profile.'
}

function credentialFields(kind: AuthProfile['kind'], fields: Record<string, FormDataEntryValue>) {
  if (kind !== 'dynamic' && kind !== 'oauth2') return fields
  const { lifetime, expiry_path, scope, ...config } = fields
  return { token: {
    ...config, headers: config.headers || '{}', payload: config.payload || '{}',
    lifetime: lifetime ? Number(lifetime) : null, expiry_path: expiry_path || null, scope: scope || null,
  } }
}

function TokenFields({ oauth }: { oauth: boolean }) {
  const [method, setMethod] = useState('POST')
  return <fieldset className="stack token-settings">
    <legend>Token generation</legend>
    <small>The operator must approve this exact login URL and method separately. Choose a trusted provider only.</small>
    <label><span className="required-label">Approved authentication URL</span><input name="endpoint" type="url" required
      placeholder="https://identity.example.com/token" maxLength={2048} /></label>
    {oauth ? <>
      <p>POST using client_secret_basic and the client_credentials grant.</p>
      <label><span className="required-label">Client ID</span><input name="client_id" type="password" required autoComplete="off" /></label>
      <label><span className="required-label">Client secret</span><input name="client_secret" type="password" required autoComplete="new-password" /></label>
      <label>Scope (optional)<input name="scope" type="password" autoComplete="off" /></label>
    </> : <>
      <label><span className="required-label">Authentication method</span><select required name="method" value={method} onChange={(event) => setMethod(event.target.value)}>
        {['POST', 'GET', 'PUT', 'PATCH'].map((item) => <option key={item}>{item}</option>)}
      </select></label>
      <label>Authentication headers (JSON object)<input type="password" name="headers" placeholder="{}"
        maxLength={8192} autoComplete="off" /></label>
      {method !== 'GET' && <label>Login payload (JSON object)<input name="payload" type="password"
        maxLength={16384} placeholder="{}" autoComplete="off" /></label>}
      <label><span className="required-label">Access token path</span><input name="token_path" defaultValue="access_token" required maxLength={160} />
        <small>Use a dotted JSON field, for example data.token.</small></label>
      <label>Expiry path in seconds<input name="expiry_path" placeholder="data.expires_in" maxLength={160} /></label>
    </>}
    <label>Token lifetime limit (seconds)<input type="number" min={1} max={86400} name="lifetime" />
      <small>Required if the provider omits expiry. Use a value shorter than the actual lifetime.</small></label>
  </fieldset>
}

function ProfileForm({ profile, done, cancel }: {
  profile?: AuthProfile; done: () => void; cancel: () => void
}) {
  const [kind, setKind] = useState<AuthProfile['kind']>(profile?.kind ?? 'bearer')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    const selected = fields.getAll('methods')
    fields.delete('methods')
    const { name, url, ...credentials } = Object.fromEntries(fields)
    const data = {
      name, methods: selected, kind, url: profile?.url ?? url,
      ...credentialFields(kind, credentials),
    }
    setPending(true)
    setError('')
    try {
      await request(profile ? path + '/' + profile.id : path, {
        method: profile ? 'PUT' : 'POST', body: JSON.stringify(data),
      })
      done()
    } catch (failure) {
      setError(messageFor(failure))
    } finally {
      form.querySelectorAll<HTMLInputElement>('input[type=password]').forEach((field) => { field.value = '' })
      setPending(false)
    }
  }

  return <form className="panel form-panel stack" autoComplete="off" onSubmit={save}>
    <h2>{profile ? 'Edit and rotate profile' : 'Create authentication profile'}</h2>
    <label><span className="required-label">Profile name</span><input required name="name" maxLength={80} defaultValue={profile?.name} />
      <small>Use a label only. This name is visible in your dashboard.</small></label>
    <label><span className="required-label">Approved HTTPS endpoint</span><input required type="url" name="url" maxLength={2048}
      readOnly={!!profile} defaultValue={profile?.url} placeholder="https://api.example.com/health" /></label>
    <fieldset className="profile-methods"><legend>Allowed methods</legend>
      {methods.map((method) => <label key={method}><input type="checkbox" name="methods" value={method}
        defaultChecked={profile ? profile.methods.includes(method) : method === 'GET'} />{method}</label>)}
    </fieldset>
    <label><span className="required-label">Profile type</span><select required disabled={!!profile} value={kind}
      onChange={(event) => setKind(event.target.value as AuthProfile['kind'])}>
      {Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {kind === 'api_key' && <label><span className="required-label">API key header</span><input name="header_name" required defaultValue="X-API-Key" /></label>}
    {kind === 'basic' && <label><span className="required-label">Username</span><input type="password" name="username" autoComplete="off" required /></label>}
    {kind === 'dynamic' || kind === 'oauth2' ? <TokenFields key={kind} oauth={kind === 'oauth2'} /> :
      <label><span className="required-label">{kind === 'basic' ? 'Password' : kind === 'api_key' ? 'API key value' : 'Access token'}</span><input key={kind} type="password" name="secret" autoComplete="new-password" maxLength={2048} required />
      </label>}
    <small>Use a label without sensitive data. Enter fresh credentials on every save. Existing values cannot be displayed. Changes affect all linked monitors.</small>
    <Feedback error={error} />
    <div className="actions">
      <button className="button primary" disabled={pending}>Save profile</button>
      <button className="button secondary" type="button" onClick={cancel} disabled={pending}>Cancel</button>
    </div>
  </form>
}

function ProfileCard({ profile, edit, reload }: {
  profile: AuthProfile; edit: () => void; reload: () => void
}) {
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  async function perform(action: 'test' | 'revoke') {
    if (action === 'revoke' && !window.confirm('Revoke this profile? Linked monitors will lose access.')) return
    setPending(true)
    setNotice('')
    setError('')
    const route = path + '/' + profile.id
    try {
      if (action === 'test') {
        const result = await request<{ ok: boolean; message: string; status: number | null }>(
          route + '/test', { method: 'POST' },
        )
        const message = (result.status ? 'HTTP ' + result.status + ' - ' : '') + result.message
        if (result.ok) setNotice(message)
        else setError(message)
      } else {
        await request(route, { method: 'DELETE' })
        reload()
      }
    } catch (failure) {
      setError(messageFor(failure))
    } finally {
      setPending(false)
    }
  }

  return <section className="panel account-panel stack">
    <h2>{profile.name}</h2>
    <p>{labels[profile.kind]} - {profile.methods.join(', ')} - Revision {profile.version}</p>
    <span className="endpoint">{profile.url}</span>
    {profile.revoked_at ? <p>Revoked</p> : <>
      <div className="actions">
        <button className="button secondary" disabled={pending} onClick={() => perform('test')}>Test Authentication</button>
        <button className="button secondary" disabled={pending} onClick={edit}>Edit and rotate</button>
        <button className="button danger" disabled={pending} onClick={() => perform('revoke')}>Revoke</button>
      </div>
      <small>Testing uses HEAD or GET on this URL and may request a new token from the login endpoint.</small>
    </>}
    <Feedback error={error} />
    {notice && <p role="status">{notice}</p>}
  </section>
}

export function AuthProfilesPage() {
  const account = useResource<{ email_verified_at: string | null }>('/auth/me')
  const verified = account.data?.email_verified_at
  return <>
    <PageHeading title="Authentication Profiles" subtitle="Manage access to protected endpoints." />
    <Feedback {...account} retry={account.reload} />
    {account.data && !verified && <section className="panel form-panel stack">
      <h2>Confirm your email first</h2>
      <p>Use your inbox to claim this account before adding credentials.</p>
      <Link to="/verify-email">Verify email</Link>
    </section>}
    {verified && <VerifiedProfiles />}
  </>
}

function VerifiedProfiles() {
  const profiles = useResource<AuthProfile[]>(path)
  const [editing, setEditing] = useState<AuthProfile | 'new' | null>(null)
  return <>
    {!editing && <div className="actions">
      <button className="button primary" onClick={() => setEditing('new')}>New profile</button>
    </div>}
    {editing
      ? <ProfileForm profile={editing === 'new' ? undefined : editing} cancel={() => setEditing(null)}
        done={() => { setEditing(null); profiles.reload() }} />
      : <>
        <Feedback {...profiles} retry={profiles.reload} />
        {profiles.data?.length === 0 && <section className="panel form-panel">Create a profile to authenticate a monitor.</section>}
        <div className="account-grid">{profiles.data?.map((profile) => <ProfileCard key={profile.id}
          profile={profile} edit={() => setEditing(profile)} reload={profiles.reload} />)}</div>
      </>}
  </>
}
