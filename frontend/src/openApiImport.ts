import type { Method } from './api'

export const maxDocumentBytes = 1024 * 1024

const methods = ['get', 'head', 'post', 'put', 'patch', 'delete', 'options', 'trace', 'query'] as const
const monitorMethods: ReadonlySet<string> = new Set(['GET', 'HEAD', 'POST', 'PUT', 'PATCH'])

type Fields = Record<string, unknown>

export interface DocumentOperation {
  method: string
  monitorMethod: Method | null
  path: string
  name: string
  server: string
  status: number | null
  requiresAuth: boolean
  requiresInput: boolean
}

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function fields(value: unknown): Fields {
  return isFields(value) ? value : {}
}

function text(value: unknown, limit: number): string {
  return typeof value === 'string' ? value.trim().slice(0, limit) : ''
}

function serverUrl(servers: unknown): string {
  if (!Array.isArray(servers) || servers.length === 0) return ''
  const server = fields(servers[0])
  const variables = fields(server.variables)
  return text(server.url, 2048).replace(/\{([^{}]+)\}/g, (placeholder: string, key: string) =>
    text(fields(variables[key]).default, 256) || placeholder,
  )
}

function swaggerServer(document: Fields, operation: Fields): string {
  const host = text(document.host, 255)
  const base = text(document.basePath, 2048)
  const schemes = operation.schemes ?? document.schemes
  const scheme = Array.isArray(schemes) ? schemes.find((item) => item === 'https' || item === 'http') : 'https'
  return host && scheme ? `${scheme}://${host}${base}` : ''
}

function successStatus(responses: unknown): number | null {
  const codes = Object.keys(fields(responses)).filter((code) => /^2\d\d$/.test(code)).sort()
  return codes.length ? Number(codes[0]) : null
}

function requiredParameters(value: unknown): boolean {
  return Array.isArray(value) && value.some((entry) => {
    const parameter = fields(entry)
    return parameter.required === true || typeof parameter.$ref === 'string'
  })
}

function readDocument(source: string): Fields & { paths: Fields } {
  let parsed: unknown
  try {
    parsed = JSON.parse(source.replace(/^\uFEFF/, ''))
  } catch {
    throw new Error('Upload a valid OpenAPI or Swagger JSON file.')
  }
  const document = fields(parsed)
  const swagger = document.swagger === '2.0'
  if (!swagger && !/^3\.\d+\.\d+$/.test(text(document.openapi, 24))) {
    throw new Error('Use an OpenAPI 3 or Swagger 2.0 JSON export.')
  }
  if (!isFields(document.paths)) {
    throw new Error('The document does not contain an API paths object.')
  }
  return { ...document, paths: document.paths }
}

function describeOperation(
  document: Fields,
  path: string,
  pathItem: Fields,
  verb: string,
  operation: Fields,
): DocumentOperation {
  const method = verb.toUpperCase()
  const security = operation.security ?? document.security
  return {
    method,
    monitorMethod: monitorMethods.has(method) ? method as Method : null,
    path,
    name: text(operation.summary, 100) || text(operation.operationId, 100) || `${method} ${path}`.slice(0, 100),
    server: document.swagger === '2.0'
      ? swaggerServer(document, operation)
      : serverUrl(operation.servers ?? pathItem.servers ?? document.servers),
    status: successStatus(operation.responses),
    requiresAuth: Array.isArray(security) && security.length > 0
      && !security.some((requirement) => isFields(requirement) && Object.keys(requirement).length === 0),
    requiresInput: /[{}]/.test(path) || requiredParameters(pathItem.parameters)
      || requiredParameters(operation.parameters) || fields(operation.requestBody).required === true
      || typeof fields(operation.requestBody).$ref === 'string',
  }
}

export function parseApiDocument(source: string): { title: string; operations: DocumentOperation[]; skippedPaths: number } {
  const document = readDocument(source)
  const operations: DocumentOperation[] = []
  let skippedPaths = 0
  for (const [path, entry] of Object.entries(document.paths)) {
    if (!path.startsWith('/') || path.length > 2048) continue
    const pathItem = fields(entry)
    if (typeof pathItem.$ref === 'string') skippedPaths += 1
    for (const verb of methods) {
      const operation = pathItem[verb]
      if (!isFields(operation)) continue
      if (operations.length >= 500) throw new Error('This file has more than 500 operations. Export a smaller document.')
      operations.push(describeOperation(document, path, pathItem, verb, operation))
    }
  }
  return { title: text(fields(document.info).title, 120), operations, skippedPaths }
}

export function importedUrl(server: string, path: string): string {
  if (!server || /[{}?#\\\s]/.test(server) || /^\/\//.test(path) || /[?#\\\s]/.test(path)) return ''
  try {
    const base = new URL(server)
    if (!['http:', 'https:'].includes(base.protocol) || base.username || base.password) return ''
    const url = `${base.origin}${base.pathname.replace(/\/+$/, '')}${path}`
    return url.length <= 2048 ? url : ''
  } catch {
    return ''
  }
}
