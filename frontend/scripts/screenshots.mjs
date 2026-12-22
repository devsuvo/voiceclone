// Visual check: screenshot every page at 390 / 768 / 1024 / 1440 and report overflow.
//   node scripts/screenshots.mjs [baseUrl] [outDir]
import puppeteer from 'puppeteer-core'
import { mkdirSync } from 'node:fs'
import path from 'node:path'

const BASE = process.argv[2] || 'http://127.0.0.1:8070'
const OUT = process.argv[3] || path.resolve('screenshots')
const CHROME = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const WIDTHS = [390, 768, 1024, 1440]
const PAGES = (process.env.PAGES || 'studio:/,voices:/voices,history:/history,settings:/settings')
  .split(',').map((p) => p.split(':'))

mkdirSync(OUT, { recursive: true })
const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ['--hide-scrollbars'] })
let problems = 0

async function check(page, label) {
  const issues = await page.evaluate(() => {
    const out = []
    const vw = document.documentElement.clientWidth
    if (document.documentElement.scrollWidth > vw + 1) out.push(`page scrolls sideways (${document.documentElement.scrollWidth} > ${vw})`)
    for (const el of document.querySelectorAll('button, a.btn, .chip, h1, h2, h3, .nav-link, .pick, .icon-btn, .input, .select')) {
      const r = el.getBoundingClientRect()
      if (!r.width || !r.height) continue
      if (r.right > vw + 1 || r.left < -1) out.push(`off-screen: <${el.tagName.toLowerCase()} class="${el.className}"> "${(el.textContent || '').trim().slice(0, 30)}"`)
      if (el.matches('button, a.btn, .chip') && el.scrollWidth > el.clientWidth + 2) out.push(`cut text: "${(el.textContent || '').trim().slice(0, 30)}"`)
    }
    return [...new Set(out)]
  })
  for (const i of issues) { problems++; console.log(`  PROBLEM ${label}: ${i}`) }
}

for (const width of WIDTHS) {
  const page = await browser.newPage()
  await page.setViewport({ width, height: width < 768 ? 844 : 900, deviceScaleFactor: 1 })
  for (const [name, route] of PAGES) {
    await page.goto(BASE + route, { waitUntil: 'networkidle0' })
    await new Promise((r) => setTimeout(r, 500))
    await check(page, `${name}@${width}`)
    await page.screenshot({ path: path.join(OUT, `${name}-${width}.png`), fullPage: true })
    if (name === 'studio') {
      const adv = await page.$('.collapse-btn')
      if (adv) {
        await adv.click()
        await new Promise((r) => setTimeout(r, 200))
        await check(page, `studio-advanced@${width}`)
        await page.screenshot({ path: path.join(OUT, `studio-advanced-${width}.png`), fullPage: true })
      }
    }
    if (name === 'voices') {
      const [add] = await page.$$('.page-head .btn.primary')
      if (add) {
        await add.click()
        await new Promise((r) => setTimeout(r, 250))
        await check(page, `voices-add@${width}`)
        await page.screenshot({ path: path.join(OUT, `voices-add-${width}.png`) })
        const tabs = await page.$$('.tab')
        if (tabs[1]) {
          await tabs[1].click()
          await new Promise((r) => setTimeout(r, 200))
          await check(page, `voices-record@${width}`)
          await page.screenshot({ path: path.join(OUT, `voices-record-${width}.png`) })
        }
      }
    }
  }
  await page.close()
  console.log(`width ${width}: done`)
}
await browser.close()
console.log(problems ? `${problems} layout problem(s) found` : 'No layout problems found')
console.log(`Screenshots: ${OUT}`)
