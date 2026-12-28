import { ArrowLeft } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { Monitor } from './api'
import { MonitorForm, type MonitorDraft } from './MonitorPages'
import { importedUrl, maxDocumentBytes, parseApiDocument, type DocumentOperation } from './openApiImport'
import { Empty, Feedback, PageHeading } from './ui'

function operationKey(operation: DocumentOperation) {
  return `${operation.method} ${operation.path}`
}

export function OpenApiImportPage() {
  const [apiDocument, setApiDocument] = useState<ReturnType<typeof parseApiDocument> | null>(null)
  const [baseUrl, setBaseUrl] = useState('')
  const [baseError, setBaseError] = useState('')
  const baseField = useRef<HTMLInputElement>(null)
  const [filter, setFilter] = useState('')
  const [draft, setDraft] = useState<{ operation: DocumentOperation; input: MonitorDraft } | null>(null)
  const [configured, setConfigured] = useState<Record<string, Monitor>>({})
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const file = new FormData(event.currentTarget).get('document')
    setApiDocument(null)
    setConfigured({})
    setNotice('')
    setError('')
    setFilter('')
    setBaseUrl('')
    setBaseError('')
    if (!(file instanceof File) || !file.size || file.size > maxDocumentBytes) {
      setError('Choose a JSON file between 1 byte and 1 MiB.')
      return
    }
    setPending(true)
    try {
      setApiDocument(parseApiDocument(await file.text()))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to read the API document.')
    } finally {
      setPending(false)
    }
  }

  function configure(operation: DocumentOperation, url: string) {
    if (!operation.monitorMethod) return
    if (!importedUrl(baseUrl.trim() || operation.server, '/')) {
      setBaseError('Enter the full API base URL for this operation, including any base path.')
      baseField.current?.focus()
      return
    }
    setBaseError('')
    setDraft({
      operation,
      input: { name: operation.name, method: operation.monitorMethod, url, expectedStatus: operation.status ?? 200 },
    })
    setNotice('')
  }

  if (draft) {
    const operation = draft.operation
    return <>
      <div className="feedback" role="status">
        <span>Review {operationKey(operation)} before saving.
          {operation.requiresInput && ' Fill in required parameters or request data.'}
          {operation.requiresAuth && ' Configure a credential reference if needed.'}
          {operation.status === null && ' Confirm the expected status.'}
        </span>
      </div>
      <MonitorForm draft={draft.input} onCancelDraft={() => setDraft(null)} onSave={(monitor) => {
        setConfigured((current) => ({ ...current, [operationKey(operation)]: monitor }))
        setNotice(`Monitor created for ${operationKey(operation)}.`)
        setDraft(null)
      }} />
    </>
  }

  const operations = apiDocument?.operations.filter((operation) =>
    `${operationKey(operation)} ${operation.name}`.toLowerCase().includes(filter.trim().toLowerCase()),
  ) ?? []

  return <>
    <Link className="back-link" to="/monitors"><ArrowLeft size={16} /> Monitors</Link>
    <PageHeading title="Import API spec" subtitle="Pick an endpoint from your API document to prefill a monitor." />
    <form className="panel form-panel stack" onSubmit={preview}>
      <label><span className="required-label">API document</span><input name="document" type="file" accept=".json,application/json" required disabled={pending} />
        <small>OpenAPI 3 or Swagger 2.0 JSON export, up to 1 MiB and 500 operations.</small>
      </label>
      <Feedback error={error} />
      <div><button className="button primary" disabled={pending}>{pending ? 'Reading…' : 'Preview endpoints'}</button></div>
    </form>
    {notice && <div className="feedback success auth-notice" role="status">{notice}</div>}
    {apiDocument && <>
      <section className="panel form-panel stack">
        <h2>{apiDocument.title || 'Document endpoints'}</h2>
        <label>Override API base URL<input ref={baseField} type="url" value={baseUrl} maxLength={2048}
          aria-invalid={baseError ? true : undefined}
          onChange={(event) => { setBaseUrl(event.target.value); setBaseError('') }} placeholder="https://api.example.com/v1" />
          <small>Enter the full base URL if the document has no absolute server address.</small>
        </label>
        <Feedback error={baseError} />
        {apiDocument.skippedPaths > 0 && <p>Referenced paths were skipped. Use a bundled JSON export to include them.</p>}
        <label>Filter endpoints<input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
      </section>
      <section className="panel">
        <header className="section-heading"><h2>Endpoints</h2>
          <span className="minor">{operations.length} of {apiDocument.operations.length}</span>
        </header>
        {operations.length ? <div className="table-scroll"><table>
          <thead><tr><th>Operation</th><th>Expected status</th><th>Setup</th><th>Monitor</th></tr></thead>
          <tbody>{operations.map((operation) => {
            const key = operationKey(operation)
            const url = importedUrl(baseUrl.trim() || operation.server, operation.path)
            const savedMonitor = configured[key]
            const setup = [
              !url && 'Endpoint URL needs review',
              operation.requiresInput && 'Request data needed',
              operation.requiresAuth && 'Authentication documented',
              !operation.monitorMethod && 'Method unsupported',
            ].filter(Boolean).join(' · ')
            return <tr key={key}>
              <td><strong>{key}</strong><span className="endpoint">{operation.name}</span>
                {url && <span className="endpoint">{url}</span>}
              </td>
              <td>{operation.status ?? 'Review'}</td>
              <td>{setup || 'Review endpoint'}</td>
              <td>{savedMonitor
                ? <Link to={`/monitors/${savedMonitor.id}`}>Open monitor</Link>
                : operation.monitorMethod && <button className="button secondary" onClick={() => configure(operation, url)}
                  aria-label={`Configure ${key}`}>Configure</button>}
              </td>
            </tr>
          })}</tbody>
        </table></div> : <Empty title="No matching endpoints"><p>Check the filter or upload a document with API paths.</p></Empty>}
      </section>
    </>}
  </>
}
