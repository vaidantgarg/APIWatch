import { useEffect, useState } from 'react'

export type State = 'UP' | 'DOWN' | 'DEGRADED' | 'UNKNOWN' | 'PAUSED'
export type Method = 'GET' | 'HEAD' | 'POST' | 'PUT' | 'PATCH'
export type Json = null | boolean | number | string | Json[] | { [key: string]: Json }
export type AuthKind = 'none' | 'bearer' | 'api_key' | 'basic' | 'dynamic' | 'oauth2'
export type AssertionKind = 'json_equals' | 'json_exists' | 'contains_text'

export interface RequestEntry {
  name: string
  value: string
}

export interface RequestConfig {
  params: RequestEntry[]
  headers: RequestEntry[]
  authorization: { kind: AuthKind; credentialRef?: string | null }
  jsonBody: Json
  assertions: { kind: AssertionKind; path?: string | null; value?: Json }[]
}

export interface MonitorInput {
  name: string
  url: string
  method: Method
  requestConfig: RequestConfig
  intervalMinutes: number
  expectedStatus: number
  timeoutMs: number
  latencyThresholdMs: number
}

export interface Monitor extends MonitorInput {
  id: number
  paused: boolean
  state: State
  nextCheckAt: string
  archivedAt: string | null
  tlsExpiresAt: string | null
  tlsCheckedAt: string | null
}

export interface Check {
  id: number
  checkedAt: string
  statusCode: number | null
  latencyMs: number
  success: boolean
  errorType: string | null
}

export interface Incident {
  id: number
  monitorId: number
  monitorName: string
  kind: 'DOWN' | 'DEGRADED' | 'TLS_EXPIRY'
  openedAt: string
  closedAt: string | null
  resolution: string | null
  durationSeconds: number
  tlsHostname: string | null
  tlsExpiresAt: string | null
}

export interface Notification {
  id: number
  incidentId: number
  monitorName: string
  kind: string
  eventType: string
  channel: string
  deliveryStatus: string
  attempts: number
  createdAt: string
}

export interface AuthProfile {
  id: string
  name: string
  kind: Exclude<AuthKind, 'none'>
  url: string
  methods: Method[]
  version: number
  revoked_at: string | null
  updated_at: string
}

export interface Metrics {
  authenticationFailures: number
  completed: number
  successful: number
  uptime: number | null
  failurePercentage: number | null
  averageLatencyMs: number | null
  minLatencyMs: number | null
  maxLatencyMs: number | null
}

export interface Dashboard {
  total: number
  states: Record<State, number>
  activeIncidents: number
}

export interface History {
  items: Check[]
  total: number
}

const tokenKey = 'apiwatch.session'

export const session = {
  get: () => sessionStorage.getItem(tokenKey),
  set: (token: string | null, message?: string) => {
    if (token) sessionStorage.setItem(tokenKey, token)
    else sessionStorage.removeItem(tokenKey)
    window.dispatchEvent(new CustomEvent('apiwatch-session', { detail: message }))
  },
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = session.get()
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`/api${path}`, { ...options, headers })
  if (!response.ok) {
    if (response.status === 401 && token && session.get() === token) session.set(null)
    const payload = await response.json().catch(() => null)
    const detail = payload?.detail
    const message = Array.isArray(detail)
      ? detail.map((item: { loc?: string[]; msg?: string }) => {
          const field = item.loc?.at(-1)
          return field && field !== 'body' ? `${field}: ${item.msg}` : item.msg
        }).join(' ')
      : detail
    throw new Error(typeof message === 'string' ? message : `Request failed (HTTP ${response.status}).`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function useResource<T>(path: string) {
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState<{ key: string; data?: T; error?: string } | null>(null)
  const key = `${path}:${version}`

  useEffect(() => {
    const controller = new AbortController()
    request<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ key, data })
      },
      (error: Error) => {
        if (!controller.signal.aborted) setResult({ key, error: error.message })
      },
    )
    return () => controller.abort()
  }, [key, path])

  const current = result?.key === key ? result : null
  return {
    data: current?.data,
    error: current?.error,
    loading: current === null,
    reload: () => setVersion((value) => value + 1),
  }
}

export function dateTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '—'
}

const authenticationLabels: Record<string, string> = {
  authentication_failed: 'Authentication failed. Check or rotate your credentials.',
  auth_denied: 'Access denied. Check permissions and scope.',
  auth_migration_required: 'Legacy credential blocked. Verify ownership and request migration.',
  auth_unavailable: 'Profile revoked, unavailable or no longer approved. Check the profile.',
  auth_expired: 'Token expired before use. Review the lifetime.',
  auth_timeout: 'Authentication endpoint timed out.',
  auth_connection: 'Authentication endpoint unavailable.',
  auth_invalid_response: 'Invalid token response. Review token and expiry fields.',
  auth_rejected: 'Authentication provider rejected the login. Check credentials.',
}

export function displayLabel(value: string): string {
  if (Object.hasOwn(authenticationLabels, value)) return authenticationLabels[value]
  if (value === 'TLS_EXPIRY') return 'TLS certificate'
  if (value === 'tls_expired') return 'TLS certificate expired'
  if (value === 'tls_invalid') return 'TLS certificate verification failed'
  return value.toLowerCase().replaceAll('_', ' ').replace(/^./, (letter) => letter.toUpperCase())
}
