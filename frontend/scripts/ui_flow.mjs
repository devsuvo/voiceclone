// Real end-to-end flow through the UI: add a voice -> generate -> play -> see it in History.
//   node scripts/ui_flow.mjs <reference-audio> [baseUrl] [outDir]
import puppeteer from 'puppeteer-core'
import { mkdirSync } from 'node:fs'
import path from 'node:path'

const REF = process.argv[2]
const BASE = process.argv[3] || 'http://127.0.0.1:8070'
const OUT = process.argv[4] || path.resolve('screenshots')
const CHROME = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const NAME = `UI Flow ${new Date().toISOString().slice(11, 19)}`
const TEXT = 'Hello from the new studio page. The interface is working.'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
if (!REF) throw new Error('Pass the reference audio path.')
mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({
  executablePath: CHROME, headless: true, protocolTimeout: 0,
  args: ['--autoplay-policy=no-user-gesture-required', '--hide-scrollbars'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1280, height: 900 })
const step = (s) => console.log(`[${new Date().toLocaleTimeString()}] ${s}`)
const clickText = async (selector, text) => {
  const handle = await page.evaluateHandle((sel, t) =>
    [...document.querySelectorAll(sel)].find((e) => e.textContent.trim().includes(t)), selector, text)
  if (!handle.asElement()) throw new Error(`No ${selector} with text "${text}"`)
  await handle.asElement().click()
}

try {
  // 1. add a voice
  await page.goto(`${BASE}/voices`, { waitUntil: 'networkidle0' })
  await clickText('button', 'Add voice')
  await page.waitForSelector('.dialog')
  const saveDisabled = () => page.$eval('.dialog-foot .btn.primary', (b) => b.disabled)
  await (await page.$('.dialog input[type=file]')).uploadFile(REF)
  await page.type('#v-name', NAME)
  if (!(await saveDisabled())) throw new Error('Save must stay disabled until consent is ticked')
  step('Save is disabled without consent: OK')
  await page.click('.consent input[type=checkbox]')
  if (await saveDisabled()) throw new Error('Save should be enabled after consent')
  await page.click('.dialog-foot .btn.primary')
  await page.waitForFunction((n) => [...document.querySelectorAll('.voice-card h3')].some((h) => h.textContent === n), { timeout: 60000 }, NAME)
  step(`Voice "${NAME}" added`)
  await sleep(400)
  if (await page.$('.dialog')) await clickText('.dialog button', 'OK').catch(() => {})
  await page.screenshot({ path: path.join(OUT, 'flow-1-voices.png') })

  // 2. generate in Studio
  await page.goto(`${BASE}/`, { waitUntil: 'networkidle0' })
  await clickText('.pick', NAME)
  await page.type('textarea', TEXT)
  step('Waiting for the model to be ready...')
  await page.waitForFunction(() => !document.querySelector('.studio-actions .btn.primary')?.disabled, { timeout: 15 * 60000, polling: 1000 })
  await page.keyboard.down('Control'); await page.keyboard.press('Enter'); await page.keyboard.up('Control')
  await page.waitForSelector('.progress', { timeout: 15000 })
  step('Generate started with Ctrl+Enter (progress shown)')
  await page.screenshot({ path: path.join(OUT, 'flow-2-generating.png') })
  await page.waitForFunction(() => document.querySelector('.player') || document.querySelector('.notice.err'), { timeout: 20 * 60000, polling: 1000 })
  if (await page.$('.notice.err')) throw new Error('Generation failed: ' + (await page.$eval('.notice.err', (e) => e.textContent)))
  step('Result card: ' + (await page.$$eval('section[aria-live] .chip', (c) => c.map((x) => x.textContent).join(' | '))))

  // 3. play it
  await page.waitForFunction(() => !document.querySelector('.player button').disabled, { timeout: 30000 })
  await page.click('.player button')
  await sleep(2500)
  const time = await page.$eval('.player .time', (e) => e.textContent)
  step(`Player time after 2.5 s of playback: ${time}`)
  if (time.startsWith('0:00 /') ) throw new Error('Playback did not advance')
  await page.screenshot({ path: path.join(OUT, 'flow-3-result.png') })

  // 4. history
  await page.goto(`${BASE}/history`, { waitUntil: 'networkidle0' })
  const first = await page.$eval('.h-item .h-text', (e) => e.textContent)
  const chips = await page.$$eval('.h-item:first-child .chip', (c) => c.map((x) => x.textContent).join(' | '))
  if (first !== TEXT) throw new Error(`History top item is "${first}"`)
  step(`History shows it first: ${chips}`)
  await page.click('.h-item:first-child .icon-btn.solid')
  await page.waitForSelector('.h-player .player')
  await sleep(1500)
  await page.screenshot({ path: path.join(OUT, 'flow-4-history.png') })
  console.log('UI FLOW OK')
} catch (err) {
  await page.screenshot({ path: path.join(OUT, 'flow-error.png') })
  console.log('UI FLOW FAILED: ' + err.message)
  process.exitCode = 1
} finally {
  await browser.close()
}
