// Screenshot the Voices page and the Add voice dialog (Upload + Record) at 390 / 768 / 1024 / 1440.
//   node scripts/shot_dialog.mjs [baseUrl] [outDir]
import puppeteer from 'puppeteer-core'
import { mkdirSync } from 'node:fs'
import path from 'node:path'

const BASE = process.argv[2] || 'http://127.0.0.1:8070'
const OUT = process.argv[3] || path.resolve('screenshots')
const CHROME = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({ executablePath: CHROME, headless: true })
let problems = 0
for (const width of [390, 768, 1024, 1440]) {
  const page = await browser.newPage()
  await page.setViewport({ width, height: 900 })
  await page.goto(`${BASE}/voices`, { waitUntil: 'networkidle0' })
  await page.screenshot({ path: path.join(OUT, `voices-${width}.png`) })
  await page.click('.page-head .btn.primary')
  await page.waitForSelector('.dialog .pick-chip')
  const chips = await page.$$('.dialog .pick-chip')
  await chips[1].click() // also pick Bangla
  await new Promise((r) => setTimeout(r, 200))
  const info = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth
    const d = document.querySelector('.dialog').getBoundingClientRect()
    const offscreen = [...document.querySelectorAll('.dialog *')].filter((e) => {
      const r = e.getBoundingClientRect()
      return r.width && (r.right > vw + 1 || r.left < -1)
    }).length
    return {
      selected: [...document.querySelectorAll('.pick-chip.blue')].map((c) => c.textContent),
      dialogFits: d.left >= 0 && d.right <= vw + 1,
      offscreen,
      sideScroll: document.documentElement.scrollWidth > vw + 1,
    }
  })
  if (!info.dialogFits || info.offscreen || info.sideScroll) problems++
  console.log(width, JSON.stringify(info))
  await page.screenshot({ path: path.join(OUT, `add-voice-${width}.png`) })

  // Record tab: Bangla is picked, so the Bangla script must show; the switch must bring English back.
  const readScript = () => page.evaluate(() => {
    const vw = document.documentElement.clientWidth
    return {
      lang: document.querySelector('.read-box').lang,
      bangla: /[\u0980-\u09FF]/.test(document.querySelector('.read-box').textContent),
      active: document.querySelector('.script-chip.blue').textContent,
      languages: [...document.querySelectorAll('.pick-chip.blue')].map((c) => c.textContent),
      offscreen: [...document.querySelectorAll('.dialog *')].filter((e) => {
        const r = e.getBoundingClientRect()
        return r.width && (r.right > vw + 1 || r.left < -1)
      }).length,
    }
  })
  await (await page.$$('.dialog .tab'))[1].click()
  await page.waitForSelector('.read-box')
  const bn = await readScript()
  await page.screenshot({ path: path.join(OUT, `record-bangla-${width}.png`) })
  await (await page.$$('.script-chip'))[0].click()
  const en = await readScript()
  await page.screenshot({ path: path.join(OUT, `record-english-${width}.png`) })
  // English-only voice: choosing the Bangla script by hand must also tick Bangla.
  await (await page.$$('.dialog .pick-chip'))[1].click()
  await (await page.$$('.script-chip'))[1].click()
  const picked = await readScript()
  if (!bn.bangla || en.bangla || !picked.bangla || picked.languages.length !== 2 || bn.offscreen || en.offscreen) problems++
  console.log(width, 'record', JSON.stringify({ bn, en, picked }))
  await page.close()
}
await browser.close()
console.log(problems ? `${problems} problem(s)` : 'No layout problems found')
