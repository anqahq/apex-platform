/**
 * Widget embed tests — no running backend needed.
 *
 * Strategy:
 *  - page.route() routes http://apex-test.invalid/ to serve the embed HTML
 *  - page.route() routes http://apex-test.invalid/widget.js from the built file on disk
 *  - page.route() routes the public API endpoints to mock responses
 *  - Everything runs on the same fake origin → no CORS complexity
 *  - page.goto() gives the page a real origin → document.currentScript is set correctly
 *
 * Run after building the widget:  npm run build:widget && npm run test:widget
 */

import { readFileSync } from 'fs'
import { join } from 'path'
import { expect, Page, Route, test } from '@playwright/test'

const WIDGET_JS = readFileSync(join(__dirname, '../public/widget.js'), 'utf-8')

const HOST = 'http://apex-test.invalid'
const AGENT_ID = 'aaaaaaaa-0000-0000-0000-000000000001'
const TOKEN = 'apx_pub_testtoken'

type ChatHandler = (route: Route) => void | Promise<void>

function makePageHtml(token: string): string {
  return `<!DOCTYPE html>
<html><body>
<p>Host page — must not be affected by widget CSS.</p>
<script
  src="${HOST}/widget.js"
  data-agent-id="${AGENT_ID}"
  data-token="${token}"
  data-api-base="${HOST}"
  data-welcome-message="Hi! How can I help?"
  data-theme="light"
  data-position="bottom-right"
></script>
</body></html>`
}

function chatResponse(n: number, conversationId = 'conv-111'): string {
  return JSON.stringify({
    id: `msg-${n}`,
    role: 'assistant',
    content: `Turn ${n}`,
    timestamp: new Date().toISOString(),
    iterations: 1,
    low_confidence: false,
    session_id: 'sess-abc',
    conversation_id: conversationId,
  })
}

async function mountWidget(page: Page, chatHandler: ChatHandler, token = TOKEN) {
  // Serve the embed HTML page
  await page.route(`${HOST}/`, (route) => {
    route.fulfill({ contentType: 'text/html', body: makePageHtml(token) })
  })

  // Serve widget.js from disk (same origin → no CORS)
  await page.route(`${HOST}/widget.js`, (route) => {
    route.fulfill({ contentType: 'application/javascript', body: WIDGET_JS })
  })

  // Mock the manifest endpoint
  await page.route(`${HOST}/api/v1/public/agents/${AGENT_ID}/manifest`, (route) => {
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        agent_id: AGENT_ID,
        name: 'Test Agent',
        accepted_mime_types: [],
        attachments_enabled: false,
      }),
    })
  })

  // Wire the caller-supplied chat handler
  await page.route(`${HOST}/api/v1/public/chat`, chatHandler)

  await page.goto(`${HOST}/`, { waitUntil: 'networkidle' })
}

// Helpers — Playwright auto-pierces shadow DOM in v1.20+
const bubble = (page: Page) => page.locator('.apex-bubble')
const panel = (page: Page) => page.locator('.apex-panel')
const input = (page: Page) => page.locator('.apex-input')
const sendBtn = (page: Page) => page.locator('.apex-send')
const errorEl = (page: Page) => page.locator('.apex-error')

// ── E2: Embed smoke ──────────────────────────────────────────────────────────

test('bubble mounts and welcome message shown on open', async ({ page }) => {
  let n = 0
  await mountWidget(page, (route) => {
    route.fulfill({ contentType: 'application/json', body: chatResponse(++n) })
  })

  await expect(bubble(page)).toBeVisible()
  await expect(panel(page)).not.toBeVisible()

  await bubble(page).click()
  await expect(panel(page)).toBeVisible()
  await expect(page.locator('.apex-message--assistant').first()).toContainText('Hi! How can I help?')
})

test('conversation_id is reused across turns', async ({ page }) => {
  const bodies: Array<{ message: string; conversation_id?: string }> = []
  let n = 0

  await mountWidget(page, async (route) => {
    bodies.push(await route.request().postDataJSON())
    route.fulfill({ contentType: 'application/json', body: chatResponse(++n) })
  })

  await bubble(page).click()

  await input(page).fill('First message')
  await sendBtn(page).click()
  await expect(page.locator('.apex-message--assistant').nth(1)).toContainText('Turn 1')

  await input(page).fill('Second message')
  await sendBtn(page).click()
  await expect(page.locator('.apex-message--assistant').nth(2)).toContainText('Turn 2')

  // First request has no conversation_id; second must carry the one returned
  expect(bodies[0].conversation_id).toBeUndefined()
  expect(bodies[1].conversation_id).toBe('conv-111')
})

// ── E3: Origin enforcement (via mocked HTTP errors) ──────────────────────────

test('401 response shows friendly error inline', async ({ page }) => {
  await mountWidget(page, (route) => {
    route.fulfill({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Invalid token' }),
    })
  })

  await bubble(page).click()
  await input(page).fill('Hello')
  await sendBtn(page).click()

  await expect(errorEl(page)).toBeVisible()
  await expect(errorEl(page)).toContainText('Invalid or revoked token')
})

test('403 response shows origin-not-allowed error inline', async ({ page }) => {
  await mountWidget(page, (route) => {
    route.fulfill({
      status: 403,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Origin not allowed' }),
    })
  })

  await bubble(page).click()
  await input(page).fill('Hello')
  await sendBtn(page).click()

  await expect(errorEl(page)).toBeVisible()
  await expect(errorEl(page)).toContainText('not authorised for this domain')
})
