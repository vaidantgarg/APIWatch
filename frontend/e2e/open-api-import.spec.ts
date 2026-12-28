import { expect, test } from '@playwright/test'

test('preview an API document, review operations, and save only the chosen approved monitor', async ({ page }) => {
  await page.goto('/register')
  await page.getByLabel('Full name').fill('Import Tester')
  await page.getByLabel('Email').fill('openapi-browser@example.com')
  await page.getByLabel('Password').fill('browser-fixture-password')
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByRole('link', { name: 'Monitors', exact: true }).click()
  await page.getByRole('link', { name: 'Import API spec' }).click()
  const upload = page.getByLabel('API document')

  async function showDocument(document: unknown) {
    await upload.setInputFiles({
      name: 'api.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(document)),
    })
    await page.getByRole('button', { name: 'Preview endpoints' }).click()
  }

  await showDocument({ routes: [] })
  await expect(page.getByRole('alert')).toContainText('OpenAPI 3 or Swagger 2.0')
  await showDocument({
    openapi: '3.1.0',
    info: { title: 'Workshop API' },
    servers: [{ url: 'https://example.com' }],
    security: [{ bearerAuth: [] }],
    paths: {
      '/health': { get: { summary: 'Service health', security: [], responses: { '204': {} } } },
      '/items/{id}': { get: { operationId: 'getItem' }, delete: {} },
      '/unapproved': { get: { summary: 'Unapproved check' } },
      '/reference': { $ref: 'https://example.com/path.json' },
    },
  })
  await expect(page.getByRole('heading', { name: 'Workshop API' })).toBeVisible()
  await expect(page.getByText('Method unsupported', { exact: false })).toBeVisible()
  await expect(page.getByText('Referenced paths were skipped.', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Configure GET /items/{id}' }).click()
  await expect(page.getByRole('status')).toContainText('Configure a credential reference')
  await page.getByRole('button', { name: 'Save monitor' }).click()
  await expect(page.getByRole('alert')).toContainText('Replace path placeholders')
  await page.getByRole('button', { name: 'Import preview' }).click()
  await page.getByRole('button', { name: 'Configure GET /unapproved' }).click()
  await page.getByRole('button', { name: 'Save monitor' }).click()
  await expect(page.getByRole('alert')).toContainText('not on the approved endpoint list')
  await page.getByRole('button', { name: 'Import preview' }).click()

  await page.getByRole('button', { name: 'Configure GET /health' }).click()
  await expect(page.getByLabel('Monitor name')).toHaveValue('Service health')
  await expect(page.getByLabel('Endpoint URL')).toHaveValue('https://example.com/health')
  await expect(page.getByLabel('Expected HTTP status')).toHaveValue('204')
  await page.getByRole('button', { name: 'Save monitor' }).click()
  await expect(page.getByRole('status')).toHaveText('Monitor created for GET /health.')
  await expect(page.getByRole('link', { name: 'Open monitor' })).toHaveCount(1)

  await showDocument({
    openapi: '3.1.0',
    paths: { '/api/auth/register': { post: { summary: 'Register', responses: { '201': {} } } } },
  })
  await page.getByRole('button', { name: 'Configure POST /api/auth/register' }).click()
  await expect(page.getByRole('alert')).toContainText('Enter the full API base URL')
  await expect(page.getByLabel('Override API base URL')).toBeFocused()
  await page.getByLabel('Override API base URL').fill('http://localhost:8000')
  await page.getByRole('button', { name: 'Configure POST /api/auth/register' }).click()
  await expect(page.getByLabel('Endpoint URL')).toHaveValue('http://localhost:8000/api/auth/register')
  await page.getByRole('button', { name: 'Import preview' }).click()

  await showDocument({
    swagger: '2.0',
    info: { title: 'Legacy API' },
    host: 'legacy.example.com',
    basePath: '/v2',
    paths: { '/health': { head: { responses: { '200': {} } } } },
  })
  await expect(page.getByText('https://legacy.example.com/v2/health')).toBeVisible()
  await page.getByLabel('Override API base URL').fill('https://example.com')
  await page.getByRole('button', { name: 'Configure HEAD /health' }).click()
  await expect(page.getByLabel('HTTP method')).toHaveValue('HEAD')
  await expect(page.getByLabel('Endpoint URL')).toHaveValue('https://example.com/health')
})
