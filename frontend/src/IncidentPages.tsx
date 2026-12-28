import { ArrowLeft, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { dateTime, displayLabel, request, useResource, type Incident, type Notification } from './api'
import { Empty, Feedback, PageHeading, Status } from './ui'

function duration(seconds: number) {
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`
}

const PAGE_SIZE = 25
const certificateEvents: Record<string, string> = {
  TLS_30D: 'Expires within 30 days',
  TLS_7D: 'Expires within 7 days',
  TLS_1D: 'Expires within 1 day',
}

function Pager({ offset, more, change }: { offset: number; more: boolean; change: (offset: number) => void }) {
  return <div className="pagination">
    <button className="button secondary" disabled={!offset} onClick={() => change(offset - PAGE_SIZE)}>Previous</button>
    <button className="button secondary" disabled={!more} onClick={() => change(offset + PAGE_SIZE)}>Next</button>
  </div>
}

export function IncidentsPage() {
  const [offset, setOffset] = useState(0)
  const incidents = useResource<Incident[]>(`/incidents?limit=${PAGE_SIZE + 1}&offset=${offset}`)
  const rows = incidents.data ?? []

  return <>
    <PageHeading title="Incidents" subtitle="Active incidents and recoveries from the last seven days."
      actions={<button className="button secondary" onClick={incidents.reload}>Refresh</button>} />
    <section className="panel">
      <Feedback {...incidents} retry={incidents.reload} />
      {incidents.data && (rows.length ? <div className="table-scroll"><table>
        <thead><tr><th>Monitor</th><th>Type</th><th>Resolution</th><th>Opened</th><th>Duration</th></tr></thead>
        <tbody>{rows.slice(0, PAGE_SIZE).map((incident) => <tr key={incident.id}>
          <td><Link className="row-link" to={`/incidents/${incident.id}`}>{incident.monitorName}</Link></td>
          <td><Status value={incident.kind} /></td>
          <td>{incident.resolution ? displayLabel(incident.resolution) : 'Open'}</td>
          <td>{dateTime(incident.openedAt)}</td><td>{duration(incident.durationSeconds)}</td>
        </tr>)}</tbody></table></div> : <Empty title="No incidents in this period">
        <p>Incidents appear here when check results meet the detection rules.</p></Empty>)}
      {incidents.data && (offset > 0 || rows.length > PAGE_SIZE) &&
        <Pager offset={offset} more={rows.length > PAGE_SIZE} change={setOffset} />}
    </section>
  </>
}

export function IncidentDetailsPage() {
  const { id } = useParams()
  return id ? <IncidentDetails key={id} id={id} /> : null
}

function IncidentDetails({ id }: { id: string }) {
  const incident = useResource<Incident>(`/incidents/${id}`)
  const [summary, setSummary] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const data = incident.data

  async function generate() {
    if (!data) return
    setError('')
    setPending(true)
    try {
      const response = await request<{ summary: string }>(`/monitors/${data.monitorId}/insights`, {
        method: 'POST', body: JSON.stringify({ incidentId: data.id }),
      })
      setSummary(response.summary)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to generate a summary.')
    } finally {
      setPending(false)
    }
  }

  return <>
    <Link className="back-link" to="/incidents"><ArrowLeft size={16} /> Incidents</Link>
    <Feedback {...incident} retry={incident.reload} />
    {data && <>
      <PageHeading title={`${data.monitorName} ${data.kind === 'TLS_EXPIRY' ? 'certificate warning' : 'incident'}`}
        subtitle={data.resolution ? displayLabel(data.resolution) : 'Open'}
        actions={<Status value={data.kind} />} />
      <section className="panel form-panel">
        <dl className="detail-grid">
          {data.kind === 'TLS_EXPIRY' && <>
            <div><dt>Hostname</dt><dd>{data.tlsHostname}</dd></div>
            <div><dt>Certificate expiry</dt><dd>{dateTime(data.tlsExpiresAt)}</dd></div>
          </>}
          <div><dt>Opened</dt><dd>{dateTime(data.openedAt)}</dd></div>
          <div><dt>Closed</dt><dd>{dateTime(data.closedAt)}</dd></div>
          <div><dt>Duration</dt><dd>{duration(data.durationSeconds)}</dd></div>
        </dl>
        <Link to={`/monitors/${data.monitorId}`}>View monitor history</Link>
      </section>
      {data.kind !== 'TLS_EXPIRY' && <section className="panel form-panel stack">
        <h2><Sparkles size={19} /> AI incident summary</h2>
        <p>Generate a summary from recorded metrics. Treat investigation suggestions as hypotheses.</p>
        <div><button disabled={pending} className="button primary" onClick={generate}>
          <Sparkles size={16} /> {pending ? 'Generating…' : 'Generate summary'}
        </button></div>
        <Feedback error={error} />
        {summary && <p className="summary" role="status">{summary}</p>}
      </section>}
    </>}
  </>
}

export function NotificationsPage() {
  const [offset, setOffset] = useState(0)
  const notices = useResource<Notification[]>(`/notifications?limit=${PAGE_SIZE + 1}&offset=${offset}`)
  const rows = notices.data ?? []

  return <>
    <PageHeading title="Notifications" subtitle="Incident alerts and email delivery status."
      actions={<button className="button secondary" onClick={notices.reload}>Refresh</button>} />
    <section className="panel">
      <Feedback {...notices} retry={notices.reload} />
      {notices.data && (rows.length ? <div className="table-scroll"><table>
        <thead><tr><th>Monitor</th><th>Event</th><th>Channel</th><th>Delivery</th><th>Created</th></tr></thead>
        <tbody>{rows.slice(0, PAGE_SIZE).map((notice) => <tr key={notice.id}>
          <td><Link className="row-link" to={`/incidents/${notice.incidentId}`}>{notice.monitorName}</Link></td>
          <td>{displayLabel(notice.kind)} · {certificateEvents[notice.eventType] ?? displayLabel(notice.eventType)}</td>
          <td>{displayLabel(notice.channel)}</td><td><Status value={notice.deliveryStatus} /></td>
          <td>{dateTime(notice.createdAt)}</td>
        </tr>)}</tbody></table></div> : <Empty title="No notifications yet">
        <p>Opening and recovery alerts will appear here.</p></Empty>)}
      {notices.data && (offset > 0 || rows.length > PAGE_SIZE) &&
        <Pager offset={offset} more={rows.length > PAGE_SIZE} change={setOffset} />}
    </section>
  </>
}
