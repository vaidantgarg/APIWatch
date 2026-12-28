import { Activity, ArrowLeft, ArrowUpRight, Pencil, Pause, Play, RefreshCw } from 'lucide-react'
import { lazy, Suspense, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  dateTime, displayLabel, request, useResource, type Dashboard, type History,
  type Method, type Metrics, type Monitor, type MonitorInput,
} from './api'
import { RequestEditor, buildRequestConfig, emptyRequest, requestDraft } from './RequestEditor'
import { AddMonitorLink, Empty, Feedback, PageHeading, Status } from './ui'

const LatencyChart = lazy(() => import('./LatencyChart'))
const demoMode = import.meta.env.DEV && import.meta.env.MODE === 'demo'

const initialMonitor: MonitorInput = {
  name: '', url: '', method: 'GET', requestConfig: emptyRequest, intervalMinutes: 5,
  expectedStatus: 200, timeoutMs: 5000, latencyThresholdMs: 1000,
}

export function MonitorTable({ monitors }: { monitors: Monitor[] }) {
  if (!monitors.length) return <Empty title="No monitors yet">
    <p>Add an approved API endpoint to start collecting checks.</p><AddMonitorLink />
  </Empty>

  return <div className="table-scroll"><table>
    <thead><tr><th>Monitor</th><th>Status</th><th>Interval</th><th>Next check</th><th aria-label="Open monitor" /></tr></thead>
    <tbody>{monitors.map((monitor) => <tr key={monitor.id}>
      <td><Link className="row-link" to={`/monitors/${monitor.id}`}>{monitor.name}</Link>
        <span className="endpoint"><strong>{monitor.method}</strong> {monitor.url}</span></td>
      <td><Status value={monitor.state} /></td><td>{monitor.intervalMinutes} min</td>
      <td>{monitor.paused ? '—' : dateTime(monitor.nextCheckAt)}</td>
      <td><Link aria-label={`Open ${monitor.name}`} className="icon-link" to={`/monitors/${monitor.id}`}>
        <ArrowUpRight size={18} /></Link></td>
    </tr>)}</tbody>
  </table></div>
}

export function DashboardPage() {
  const dashboard = useResource<Dashboard>('/dashboard')
  const monitors = useResource<Monitor[]>('/monitors')
  const stats = dashboard.data
  const cards = [
    ['Total monitors', stats?.total],
    ['Operational', stats?.states.UP],
    ['Degraded or down', stats ? stats.states.DEGRADED + stats.states.DOWN : undefined],
    ['Open incidents', stats?.activeIncidents],
  ] as const

  function refresh() { dashboard.reload(); monitors.reload() }

  return <>
    <PageHeading title="Dashboard" subtitle="Monitor status and active incidents across your endpoints."
      actions={<><button className="button secondary" onClick={refresh}><RefreshCw size={16} /> Refresh</button>
        <AddMonitorLink /></>} />
    <Feedback {...dashboard} retry={dashboard.reload} />
    {stats && <div className="stat-grid">{cards.map(([label, number]) => <div className="stat-card" key={label}>
      <p>{label}</p><strong>{number}</strong>
    </div>)}</div>}
    {stats && <div className="status-strip">
      {Object.entries(stats.states).map(([state, count]) => <div key={state}><Status value={state} /><strong>{count}</strong></div>)}
    </div>}
    <section className="panel">
      <header className="section-heading"><h2>Monitors</h2><Link to="/monitors">View all <ArrowUpRight size={15} /></Link></header>
      <Feedback {...monitors} retry={monitors.reload} />
      {monitors.data && <MonitorTable monitors={monitors.data} />}
    </section>
  </>
}

export function MonitorsPage() {
  const monitors = useResource<Monitor[]>('/monitors')
  return <>
    <PageHeading title="Monitors" subtitle="Manage endpoints, check intervals, and thresholds."
      actions={<><Link className="button secondary" to="/monitors/import">Import API spec</Link><AddMonitorLink /></>} />
    <section className="panel">
      <Feedback {...monitors} retry={monitors.reload} />
      {monitors.data && <MonitorTable monitors={monitors.data} />}
    </section>
  </>
}

export type MonitorDraft = Pick<MonitorInput, 'name' | 'url' | 'method' | 'expectedStatus'>

export function MonitorForm({ monitor, draft, onCancelDraft, onSave }: {
  monitor?: Monitor; draft?: MonitorDraft; onCancelDraft?: () => void; onSave?: (monitor: Monitor) => void
}) {
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [requestFields, setRequestFields] = useState(() => requestDraft(monitor?.requestConfig ?? emptyRequest))
  const [values, setValues] = useState<MonitorInput>(monitor ? {
    name: monitor.name, url: monitor.url, method: monitor.method, requestConfig: monitor.requestConfig,
    intervalMinutes: monitor.intervalMinutes,
    expectedStatus: monitor.expectedStatus, timeoutMs: monitor.timeoutMs, latencyThresholdMs: monitor.latencyThresholdMs,
  } : { ...initialMonitor, ...draft })

  function update<K extends keyof MonitorInput>(field: K, value: MonitorInput[K]) {
    setValues((current) => ({ ...current, [field]: value }))
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      if (draft && /[{}]/.test(values.url)) throw new Error('Replace path placeholders with concrete test values.')
      const requestConfig = buildRequestConfig(values.method, requestFields)
      const result = await request<Monitor>(monitor ? `/monitors/${monitor.id}` : '/monitors', {
        method: monitor ? 'PATCH' : 'POST',
        body: JSON.stringify({ ...values, requestConfig }),
      })
      if (onSave) onSave(result)
      else navigate(`/monitors/${result.id}`, { state: { message: monitor ? 'Monitor updated.' : 'Monitor created.' } })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to save the monitor.')
    } finally {
      setPending(false)
    }
  }

  return <>
    {onCancelDraft
      ? <button className="button secondary back-link" onClick={onCancelDraft} disabled={pending}><ArrowLeft size={16} /> Import preview</button>
      : <Link className="back-link" to={monitor ? `/monitors/${monitor.id}` : '/monitors'}><ArrowLeft size={16} /> {monitor ? monitor.name : 'Monitors'}</Link>}
    <PageHeading title={monitor ? 'Edit monitor' : 'Add monitor'} subtitle="Configure how APIWatch checks an approved endpoint." />
    <form onSubmit={submit} className="panel form-panel stack">
      <label><span className="required-label">Monitor name</span><input required maxLength={100} value={values.name} onChange={(event) => update('name', event.target.value)} /></label>
      <div className="request-target">
        <label><span className="required-label">HTTP method</span><select required value={values.method} onChange={(event) => update('method', event.target.value as Method)}>
          <option>GET</option><option>HEAD</option><option>POST</option><option>PUT</option><option>PATCH</option>
        </select></label>
        <label><span className="required-label">Endpoint URL</span><input required type="url" maxLength={2048} value={values.url}
          onChange={(event) => update('url', event.target.value)} placeholder="https://api.example.com/health" />
          <small>Use an approved base URL. POST, PUT, and PATCH also require method approval.</small>
        </label>
      </div>
      <RequestEditor url={values.url} method={values.method} value={requestFields} onChange={setRequestFields} />
      <div className="form-grid">
        <label><span className="required-label">Check interval</span><select required value={values.intervalMinutes} onChange={(event) => update('intervalMinutes', Number(event.target.value))}>
          <option value={1}>Every minute</option><option value={5}>Every 5 minutes</option><option value={15}>Every 15 minutes</option>
        </select></label>
        <label><span className="required-label">Expected HTTP status</span><input required type="number" min={100} max={599} value={values.expectedStatus}
          onChange={(event) => update('expectedStatus', Number(event.target.value))} /></label>
        <label><span className="required-label">Timeout (ms)</span><input required type="number" min={1} max={30000} value={values.timeoutMs}
          onChange={(event) => update('timeoutMs', Number(event.target.value))} /></label>
        <label><span className="required-label">Latency threshold (ms)</span><input required type="number" min={1} max={900000} value={values.latencyThresholdMs}
          onChange={(event) => update('latencyThresholdMs', Number(event.target.value))} /></label>
      </div>
      <Feedback error={error} />
      <div className="actions"><button className="button primary" disabled={pending}>{pending ? 'Saving…' : 'Save monitor'}</button>
        {onCancelDraft
          ? <button type="button" className="button secondary" onClick={onCancelDraft} disabled={pending}>Cancel</button>
          : <Link className="button secondary" to={monitor ? `/monitors/${monitor.id}` : '/monitors'}>Cancel</Link>}
      </div>
    </form>
  </>
}

export function EditMonitorPage() {
  const { id } = useParams()
  const monitor = useResource<Monitor>(`/monitors/${id}`)
  if (!monitor.data) return <Feedback {...monitor} retry={monitor.reload} />
  if (monitor.data.archivedAt) return <Feedback error="Archived monitors are read-only." />
  return <MonitorForm monitor={monitor.data} />
}

const PAGE_SIZE = 25

function CertificateDetails({ monitor }: { monitor: Monitor }) {
  const expiresAt = monitor.tlsExpiresAt
  const remainingMs = expiresAt ? Date.parse(expiresAt) - Date.now() : 0
  const days = Math.ceil(remainingMs / 86_400_000)
  const timeRemaining = days <= 0 ? 'Expiry reached' : days === 1 ? 'Less than a day' : `${days} days`
  return <section className="panel form-panel">
    <h2>TLS certificate</h2>
    {expiresAt ? <dl className="detail-grid">
      <div><dt>Observed expiry</dt><dd>{dateTime(expiresAt)}</dd></div>
      <div><dt>Time remaining</dt><dd>{timeRemaining}</dd></div>
      <div><dt>Last verified</dt><dd>{dateTime(monitor.tlsCheckedAt)}</dd></div>
    </dl> : <p>No verified certificate has been recorded yet.</p>}
  </section>
}

export function MonitorDetails({ message }: { message?: string }) {
  const { id } = useParams()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [success, setSuccess] = useState(message ?? '')
  const [pending, setPending] = useState(false)
  const [confirmArchive, setConfirmArchive] = useState(false)
  const [dates, setDates] = useState({ start: '', end: '' })
  const [filter, setFilter] = useState({ start: '', end: '', offset: 0 })
  const query = new URLSearchParams()
  if (filter.start) query.set('start', `${filter.start}T00:00:00Z`)
  if (filter.end) query.set('end', `${filter.end}T23:59:59.999999Z`)
  const monitor = useResource<Monitor>(`/monitors/${id}`)
  const metrics = useResource<Metrics>(`/monitors/${id}/metrics?${query}`)
  query.set('limit', String(PAGE_SIZE))
  query.set('offset', String(filter.offset))
  const checks = useResource<History>(`/monitors/${id}/checks?${query}`)
  const data = monitor.data

  function refreshDetails() {
    monitor.reload()
    metrics.reload()
    checks.reload()
  }

  async function runSampleChecks() {
    setPending(true)
    setError('')
    setSuccess('')
    try {
      await request(`/test-scenario/${id}`, { method: 'POST' })
      const defaultRange = { start: '', end: '' }
      setDates(defaultRange)
      setFilter({ ...defaultRange, offset: 0 })
      setSuccess('Sample checks completed.')
      refreshDetails()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to run the sample checks.')
    } finally {
      setPending(false)
    }
  }

  async function changeMonitor(archive: boolean) {
    if (!data) return
    setPending(true)
    setError('')
    setSuccess('')
    try {
      await request(`/monitors/${id}`, archive ? { method: 'DELETE' } : {
        method: 'PATCH', body: JSON.stringify({ paused: !data.paused }),
      })
      if (archive) navigate('/monitors', { replace: true })
      else {
        setSuccess(data.paused ? 'Monitoring resumed.' : 'Monitoring paused.')
        monitor.reload()
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to change this monitor.')
    } finally {
      setPending(false)
    }
  }

  if (!data) return <Feedback {...monitor} retry={monitor.reload} />
  const samples = checks.data?.items ?? []
  const stats = metrics.data
  const metricCards = stats ? [
    ['Sampled uptime', stats.uptime === null ? 'N/A' : `${stats.uptime}%`],
    ['Failure rate', stats.failurePercentage === null ? 'N/A' : `${stats.failurePercentage}%`],
    ['Average latency', stats.averageLatencyMs === null ? 'N/A' : `${stats.averageLatencyMs} ms`],
    ['Completed checks', String(stats.completed)],
  ] : []

  return <>
    <Link className="back-link" to="/monitors"><ArrowLeft size={16} /> Monitors</Link>
    <PageHeading title={data.name} subtitle={`${data.method} ${data.url}`} actions={<>
      <Status value={data.archivedAt ? 'ARCHIVED' : data.state} />
      {demoMode && data.method === 'GET' && data.state === 'UNKNOWN' && !data.paused && !data.archivedAt &&
        <button className="button primary" type="button" disabled={pending} onClick={runSampleChecks}>
          <Play size={16} /> Run sample checks
        </button>}
      {!data.archivedAt && <><button className="button secondary" disabled={pending} onClick={() => changeMonitor(false)}>
        {data.paused ? <Play size={16} /> : <Pause size={16} />}{data.paused ? 'Resume' : 'Pause'}
      </button>
      <Link className="button secondary" to={`/monitors/${id}/edit`}><Pencil size={16} /> Edit</Link></>}
    </>} />
    <Feedback error={error} />
    {success && <div className="feedback success" role="status">{success}</div>}
    <form className="filters" onSubmit={(event) => {
      event.preventDefault()
      setFilter({ ...dates, offset: 0 })
      refreshDetails()
    }}>
      <label>From (UTC)<input type="date" value={dates.start} onChange={(event) => setDates({ ...dates, start: event.target.value })} /></label>
      <label>To (UTC)<input type="date" value={dates.end} onChange={(event) => setDates({ ...dates, end: event.target.value })} /></label>
      <button className="button secondary"><RefreshCw size={16} /> Apply / refresh</button>
    </form>
    {data.url.startsWith('https://') && <CertificateDetails monitor={data} />}
    <Feedback {...metrics} retry={metrics.reload} />
    {stats && <>
      <div className="stat-grid">{metricCards.map(([label, value]) => <div className="stat-card" key={label}><p>{label}</p><strong>{value}</strong></div>)}</div>
      <p className="minor">Authentication failures: {stats.authenticationFailures} (included in completed checks).</p>
      <p className="minor">Successful latency range {stats.minLatencyMs === null ? 'N/A' : `${stats.minLatencyMs}–${stats.maxLatencyMs} ms`}.</p>
    </>}
    <section className="panel">
      <header className="section-heading"><h2><Activity size={19} /> Response time</h2>
        <span className="minor">Displayed check page</span></header>
      <Feedback {...checks} retry={checks.reload} />
      {checks.data && (samples.length ? <Suspense fallback={<Feedback loading />}>
        <LatencyChart samples={samples} />
      </Suspense> : <Empty title="No stored checks"><p>Results appear once the worker checks this monitor.</p></Empty>)}
    </section>
    {samples.length > 0 && <section className="panel">
      <header className="section-heading"><h2>Check history</h2><span className="minor">{checks.data?.total} matching checks</span></header>
      <div className="table-scroll"><table><thead><tr><th>Checked</th><th>Result</th><th>HTTP status</th><th>Latency</th><th>Reason</th></tr></thead>
        <tbody>{samples.map((check) => <tr key={check.id}><td>{dateTime(check.checkedAt)}</td>
          <td><Status value={check.success ? 'UP' : 'FAILED'} /></td><td>{check.statusCode ?? '—'}</td>
          <td>{check.latencyMs} ms</td><td>{check.errorType ? displayLabel(check.errorType) : '—'}</td></tr>)}</tbody></table></div>
      <div className="pagination">
        <button className="button secondary" disabled={!filter.offset}
          onClick={() => setFilter({ ...filter, offset: filter.offset - PAGE_SIZE })}>Previous</button>
        <button className="button secondary" disabled={filter.offset + PAGE_SIZE >= (checks.data?.total ?? 0)}
          onClick={() => setFilter({ ...filter, offset: filter.offset + PAGE_SIZE })}>Next</button>
      </div>
    </section>}
    {!data.archivedAt && <section className="panel archive">
      <div><h2>Archive monitor</h2><p>Stop future checks and remove this endpoint from active monitors.</p></div>
      {confirmArchive ? <div className="actions">
        <button className="button danger" disabled={pending} onClick={() => changeMonitor(true)}>Confirm archive</button>
        <button className="button secondary" onClick={() => setConfirmArchive(false)}>Cancel</button>
      </div> : <button className="button secondary" onClick={() => setConfirmArchive(true)}>Archive</button>}
    </section>}
  </>
}
