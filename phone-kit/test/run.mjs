// Runs an app's phone/test.mjs. On a computer (dev.py, a phone-sized browser window):
//   node run.mjs path/to/phone [dark]
// or in the real app on a connected (emulated) phone:
//   node run.mjs path/to/phone --device PACKAGE
import { createRequire } from 'module'
import { spawn, execFileSync } from 'child_process'
import { mkdirSync, writeFileSync } from 'fs'
import { resolve } from 'path'
import { pathToFileURL } from 'url'
const require = createRequire(import.meta.url)
const { chromium, _android } = require('playwright')
const app = resolve(process.argv[2]), device = process.argv.includes('--device') && process.argv[process.argv.indexOf('--device') + 1]
const shots = resolve(process.env.SHOTS || 'screens')
mkdirSync(shots, { recursive: true })
const adb = (...a) => execFileSync('adb', a, { encoding: 'utf8', maxBuffer: 1e8, timeout: 120000 })
const sleep = ms => new Promise(r => setTimeout(r, ms))
let page, done, n = 0
const errors = []
if (device) {
  const phone = (await _android.devices())[0]
  adb('shell', 'am', 'start', '-W', '-n', `${device}/org.mcos.kit.MainActivity`)
  // (an app's screens can have a process of their own, NAME:something)
  let view
  for (const end = Date.now() + 120000; !view; await sleep(500)) {
    view = phone.webViews().find(v => v.pkg() === device || v.pkg().startsWith(device + ':'))
    if (!view && Date.now() > end) throw new Error(`${device} shows nothing. What does: ${phone.webViews().map(v => v.pkg()).join(', ') || 'no app'}`)
  }
  page = await view.page()
  done = () => phone.close()
} else {
  const port = 8700 + process.pid % 200
  const server = spawn('python3', [resolve(import.meta.dirname, '../dev.py'), app, String(port)], { stdio: 'inherit' })
  const browser = await chromium.launch()
  const context = await browser.newContext({ viewport: { width: 393, height: 852 }, deviceScaleFactor: +(process.env.SCALE || 1), hasTouch: true, isMobile: true, colorScheme: process.argv.includes('dark') ? 'dark' : 'light' })
  page = await context.newPage()
  for (let i = 0; i < 50; i++) { try { await page.goto(`http://localhost:${port}/`); break } catch (e) { await sleep(200) } }
  await page.evaluate(() => __insets(28, 20))
  done = async () => { await browser.close(); server.kill() }
}
page.setDefaultTimeout(device ? 60000 : 8000)
page.on('pageerror', e => errors.push(String(e)))
page.on('console', m => { if (m.type() === 'error' && !/404|favicon/.test(m.text())) { errors.push(m.text()) } })
const t = {
  device: !!device,
  sleep,
  async shot(name) {
    await sleep(350)
    const file = `${shots}/${String(++n).padStart(2, '0')}-${name}.png`
    if (device) writeFileSync(file, execFileSync('adb', ['exec-out', 'screencap', '-p'], { maxBuffer: 1e8, timeout: 60000 }))
    else await page.screenshot({ path: file })
  },
  /** Taps what shows this text (the topmost). */
  tap: text => page.getByText(text, { exact: true }).last().click(),
  press: label => page.getByLabel(label, { exact: true }).last().click(),
  see: (text, ms) => page.getByText(text).last().waitFor(ms ? { timeout: ms } : {}),
  async back() { if (device) { adb('shell', 'input', 'keyevent', 'BACK'); await sleep(500) } else await page.evaluate(() => __back()) },
  /** Answers the file picker, which `open` brings up. */
  async pick(files, open) {
    if (!device) { const c = page.waitForEvent('filechooser'); await open(); return (await c).setFiles(files) }
    const inside = files.map((f, i) => { const to = `/data/local/tmp/pick/${f.split('/').pop()}`; if (!i) adb('shell', 'mkdir', '-p', '/data/local/tmp/pick'); adb('push', f, to); return to })
    const dir = `/data/data/${device}/files`
    const own = adb('shell', 'stat', '-c', '%U', dir).trim()
    const moved = inside.map(f => `${dir}/pick-${f.split('/').pop()}`)
    inside.forEach((f, i) => adb('shell', `cp '${f}' '${moved[i]}' && chown ${own}:${own} '${moved[i]}' && restorecon '${moved[i]}'`))
    writeFileSync('/tmp/test-pick.json', JSON.stringify(moved))
    adb('push', '/tmp/test-pick.json', '/data/local/tmp/pick/p.json')
    adb('shell', `cp /data/local/tmp/pick/p.json ${dir}/test-pick.json && chown ${own}:${own} ${dir}/test-pick.json && restorecon ${dir}/test-pick.json`)
    await open()
  },
  adb,
  equal(a, b, what) { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${what || 'Different'}:\n  got      ${JSON.stringify(a)}\n  expected ${JSON.stringify(b)}`) },
  ok(v, what) { if (!v) throw new Error(what || 'Not true') },
  errors,
}
let failed
try {
  await page.waitForFunction(() => document.documentElement.dataset.ready, null, { timeout: 90000 })
  await (await import(pathToFileURL(resolve(app, 'test.mjs')).href)).default(page, t)
  if (errors.length) throw new Error('The page complained:\n' + errors.join('\n'))
  console.log('PASSED')
} catch (e) {
  failed = true
  console.error(e)
  if (errors.length) console.error(errors)
  await t.shot('failed').catch(() => {})
}
await done()
process.exit(failed ? 1 : 0)
