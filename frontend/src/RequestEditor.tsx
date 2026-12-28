import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useResource, type AuthProfile } from './api'
import type { AssertionKind, AuthKind, Json, Method, RequestConfig, RequestEntry } from './api'

const sections = ['Params', 'Headers', 'Authorization', 'Body', 'Assertions'] as const
type Section = typeof sections[number]

interface DraftAssertion {
  kind: AssertionKind
  path: string
  value: string
}

type RequestDraft = Omit<RequestConfig, 'jsonBody' | 'assertions'> & {
  bodyText: string
  assertions: DraftAssertion[]
}

export const emptyRequest: RequestConfig = {
  params: [], headers: [], authorization: { kind: 'none' }, jsonBody: null, assertions: [],
}

export function requestDraft(config: RequestConfig): RequestDraft {
  return {
    params: config.params,
    headers: config.headers,
    authorization: config.authorization,
    bodyText: config.jsonBody === null ? '' : JSON.stringify(config.jsonBody, null, 2),
    assertions: config.assertions.map(({ kind, path, value }) => ({
      kind, path: path ?? '',
      value: kind === 'contains_text' ? String(value ?? '') : value === undefined ? '' : JSON.stringify(value),
    })),
  }
}

function parseJson(text: string, label: string): Json {
  try {
    return JSON.parse(text) as Json
  } catch {
    throw new Error(`${label} must be valid JSON.`)
  }
}

function completeEntries(entries: RequestEntry[], label: string) {
  const entered = entries.filter(({ name, value }) => name.trim() || value)
  if (entered.some(({ name }) => !name.trim())) throw new Error(`Every ${label} needs a name.`)
  return entered
}

export function buildRequestConfig(method: Method, draft: RequestDraft): RequestConfig {
  const reference = draft.authorization.credentialRef?.trim()
  if (draft.authorization.kind !== 'none' && !reference) {
    throw new Error('Select an authentication profile in Authorization.')
  }
  const permitsBody = method !== 'GET' && method !== 'HEAD'
  const assertions = method === 'HEAD' ? [] : draft.assertions.map((assertion) => {
    if (assertion.kind === 'contains_text') {
      if (!assertion.value) throw new Error('Enter the text the response should contain.')
      return { kind: assertion.kind, value: assertion.value }
    }
    const path = assertion.path.trim()
    if (!path) throw new Error('Enter a dotted JSON field path for each JSON assertion.')
    if (assertion.kind === 'json_exists') return { kind: assertion.kind, path }
    return { kind: assertion.kind, path, value: parseJson(assertion.value, 'The assertion value') }
  })
  return {
    params: completeEntries(draft.params, 'query parameter'),
    headers: completeEntries(draft.headers, 'header'),
    authorization: { kind: draft.authorization.kind, credentialRef: draft.authorization.kind === 'none' ? null : reference },
    jsonBody: permitsBody && draft.bodyText.trim() ? parseJson(draft.bodyText, 'Request body') : null,
    assertions,
  }
}

function Entries({ rows, label, update }: {
  rows: RequestEntry[]; label: string; update: (rows: RequestEntry[]) => void
}) {
  function change(index: number, field: keyof RequestEntry, value: string) {
    update(rows.map((row, current) => current === index ? { ...row, [field]: value } : row))
  }

  return <div className="stack">
    {rows.map((row, index) => <div className="request-row" key={index}>
      <label><span className="required-label">Name</span><input required aria-label={`${label} name ${index + 1}`} maxLength={128} value={row.name}
        onChange={(event) => change(index, 'name', event.target.value)} /></label>
      <label>Value<input aria-label={`${label} value ${index + 1}`} maxLength={2048} value={row.value}
        onChange={(event) => change(index, 'value', event.target.value)} /></label>
      <button className="button secondary" type="button" aria-label={`Remove ${label.toLowerCase()} ${index + 1}`}
        onClick={() => update(rows.filter((_, current) => current !== index))}>Remove</button>
    </div>)}
    <div><button className="button secondary" type="button" disabled={rows.length >= 20}
      onClick={() => update([...rows, { name: '', value: '' }])}>Add {label.toLowerCase()}</button></div>
  </div>
}

export function RequestEditor({ url, method, value, onChange }: {
  url: string; method: Method; value: RequestDraft; onChange: (value: RequestDraft) => void
}) {
  const [section, setSection] = useState<Section>('Params')

  function update<K extends keyof RequestDraft>(field: K, next: RequestDraft[K]) {
    onChange({ ...value, [field]: next })
  }

  function updateAssertion(index: number, next: Partial<DraftAssertion>) {
    update('assertions', value.assertions.map((assertion, current) =>
      current === index ? { ...assertion, ...next } : assertion))
  }

  return <section className="request-config" aria-label="Request configuration">
    <div className="request-tabs" role="group" aria-label="Request sections">
      {sections.map((name) => <button key={name} type="button" className="request-tab"
        aria-pressed={section === name} onClick={() => setSection(name)}>{name}</button>)}
    </div>
    <div className="request-content">
      {section === 'Params' && <Entries label="Parameter" rows={value.params} update={(rows) => update('params', rows)} />}
      {section === 'Headers' && <Entries label="Header" rows={value.headers} update={(rows) => update('headers', rows)} />}
      {section === 'Authorization' && <div className="form-grid">
        <label><span className="required-label">Authentication type</span><select required value={value.authorization.kind} onChange={(event) => update('authorization', {
          credentialRef: null, kind: event.target.value as AuthKind,
        })}>
          <option value="none">None</option><option value="bearer">Bearer token</option>
          <option value="dynamic">Dynamic bearer token</option>
          <option value="oauth2">OAuth 2.0 Client Credentials</option>
          <option value="api_key">API key (header)</option><option value="basic">Basic authentication</option>
        </select></label>
        {value.authorization.kind !== 'none' && <ProfilePicker url={url} method={method}
          authorization={value.authorization} choose={(credentialRef) => update('authorization', {
            ...value.authorization, credentialRef,
          })} />}
      </div>}
      {section === 'Body' && (method === 'GET' || method === 'HEAD'
        ? <p>{method} checks send no request body.</p>
        : <label>JSON request body<textarea rows={5} maxLength={16384} value={value.bodyText}
          onChange={(event) => update('bodyText', event.target.value)} placeholder={'{"sample": true}'} spellCheck={false} />
          <small>Optional. Use test data and store credentials in Authorization.</small>
        </label>)}
      {section === 'Assertions' && (method === 'HEAD' ? <p>HEAD checks support HTTP status validation.</p> :
        <div className="stack">
          {value.assertions.map((assertion, index) => <fieldset className="request-assertion" key={index}>
            <legend>Assertion {index + 1}</legend>
            <label><span className="required-label">Assertion type</span><select required value={assertion.kind} onChange={(event) => updateAssertion(index, {
              kind: event.target.value as AssertionKind, value: '',
            })}>
              <option value="json_exists">JSON field exists</option><option value="json_equals">JSON field equals</option>
              <option value="contains_text">Response contains text</option>
            </select></label>
            {assertion.kind !== 'contains_text' && <label><span className="required-label">JSON field path</span><input required maxLength={160} value={assertion.path}
              placeholder="data.status" onChange={(event) => updateAssertion(index, { path: event.target.value })} /></label>}
            {assertion.kind !== 'json_exists' && <label><span className="required-label">{assertion.kind === 'json_equals' ? 'Expected JSON value' : 'Expected text'}</span><input required value={assertion.value} placeholder={assertion.kind === 'json_equals' ? '"healthy"' : 'healthy'}
                onChange={(event) => updateAssertion(index, { value: event.target.value })} />
            </label>}
            <div><button className="button secondary" type="button" onClick={() =>
              update('assertions', value.assertions.filter((_, current) => index !== current))}>Remove assertion</button></div>
          </fieldset>)}
          <div><button className="button secondary" type="button" disabled={value.assertions.length >= 8}
            onClick={() => update('assertions', [...value.assertions, { kind: 'json_exists', path: '', value: '' }])}>
            Add assertion
          </button></div>
        </div>)}
    </div>
  </section>
}

function sameEndpoint(approved: string, input: string) {
  try {
    return new URL(approved).href === new URL(input.trim()).href
  } catch {
    return false
  }
}

function ProfilePicker({ url, method, authorization, choose }: {
  url: string; method: Method; authorization: RequestConfig['authorization']; choose: (id: string) => void
}) {
  const profiles = useResource<AuthProfile[]>('/auth-profiles')
  const matches = (profiles.data ?? []).filter((profile) =>
    !profile.revoked_at && profile.kind === authorization.kind && profile.methods.includes(method)
    && sameEndpoint(profile.url, url))
  const selected = matches.some((item) => item.id === authorization.credentialRef)
  return <div className="stack">
    <label><span className="required-label">Authentication profile</span><select required value={selected ? authorization.credentialRef ?? '' : ''}
      onChange={(event) => choose(event.target.value)}>
      <option value="">Select a matching profile</option>
      {matches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    {profiles.error && <small>{profiles.error}</small>}
    {!profiles.loading && !matches.length && <small>Match the exact HTTPS URL, method and type.</small>}
    {!selected && authorization.credentialRef && <small>Unavailable or awaiting migration. Select a replacement.</small>}
    <Link to="/auth-profiles" target="_blank" rel="noopener noreferrer">Manage profiles in another tab</Link>
    <button type="button" className="button secondary" onClick={profiles.reload}>Refresh profiles</button>
  </div>
}
