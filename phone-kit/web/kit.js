// SPDX-License-Identifier: GPL-3.0-or-later
// The pieces the MCOS phone apps' screens are made of, and what they can ask the phone for.
import { icons } from './icons.js'

// ---------------------------------------------------------------- elements

/** h('div.card.pad', {onclick}, 'text', child, [children]) */
export function h(what, props, ...children) {
  const [tag, ...classes] = what.split('.')
  const el = document.createElement(tag || 'div')
  if (classes.length) el.className = classes.join(' ')
  if (props && (typeof props !== 'object' || props.nodeType || Array.isArray(props))) { children.unshift(props); props = null }
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue
    if (k === 'class') el.className += ' ' + v
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v)
    else if (k in el && k !== 'list') el[k] = v
    else el.setAttribute(k, v === true ? '' : v)
  }
  add(el, children)
  return el
}
function add(el, children) {
  for (const c of children.flat(9)) if (c != null && c !== false) el.append(c.nodeType ? c : String(c))
}
/** Puts other children in an element. */
export function fill(el, ...children) { el.textContent = ''; add(el, children); return el }

export function icon(name) {
  const span = document.createElement('span')
  span.innerHTML = `<svg class="icon" viewBox="0 -960 960 960" aria-hidden="true"><path d="${icons[name] || icons.info}"/></svg>`
  return span.firstChild
}

// ---------------------------------------------------------------- the phone

const calls = new Map(), listeners = {}
let last = 0
const native = window.Android
window.__reply = (id, ok, value) => { const c = calls.get(id); calls.delete(id); if (c) ok ? c[0](value) : c[1](new Problem(typeof value === 'string' ? value : 'Something went wrong.')) }
window.__event = (name, value) => { for (const f of (listeners[name] || []).slice()) f(value) }
window.__insets = (top, bottom) => { const s = document.documentElement.style; s.setProperty('--top', top + 'px'); s.setProperty('--bottom', bottom + 'px') }
window.__dark = on => { document.documentElement.classList.toggle('dark', on); window.__event('dark', on) }
window.__back = () => back()
if (native) window.__dark(native.dark())
else {
  const m = matchMedia('(prefers-color-scheme: dark)')
  window.__dark(m.matches)
  m.addEventListener('change', () => window.__dark(m.matches))
  new EventSource('/__events').onmessage = e => { const [n, v] = JSON.parse(e.data); window.__event(n, v) }
}

export class Problem extends Error { constructor(text, details) { super(text); this.details = details } }

function ask(what, args) {
  return new Promise((yes, no) => {
    const id = String(++last)
    calls.set(id, [yes, no])
    if (native) native.ask(id, what, JSON.stringify(args || {}))
    else computer(what, args || {}).then(v => window.__reply(id, true, v), e => window.__reply(id, false, e.message))
  })
}

// (on a computer, for trying and testing the screens: dev.py answers)
async function computer(what, a) {
  if (what === 'pick') return new Promise(done => {
    const i = h('input', { type: 'file', multiple: !!a.many, id: 'pick', style: { display: 'none' } })
    i.onchange = async () => {
      const out = []
      for (const f of i.files) out.push(await (await fetch('/__upload?name=' + encodeURIComponent(f.name), { method: 'POST', body: f })).json())
      i.remove(); done(out)
    }
    document.body.append(i); i.click()
  })
  const r = await fetch('/__ask?what=' + encodeURIComponent(what), { method: 'POST', body: JSON.stringify(a) })
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

export const phone = {
  /** Runs a function of phone_app.py. A Problem it raises arrives here as an error to show(). */
  async call(name, args) {
    const r = await ask('py:' + name, args)
    if (r.problem) throw new Problem(r.problem, r.details)
    return r.ok
  },
  on(name, f) { (listeners[name] = listeners[name] || []).push(f); return () => { listeners[name] = listeners[name].filter(x => x !== f) } },
  /** [{path, name, size, mime}], empty when nothing was picked. types: ['video/*'] */
  pick: (types, many) => ask('pick', { types: types || ['*/*'], many }),
  /** Into Movies, Pictures, Music or Download/<app>. {where, uri, mime, name}; view() opens it */
  save: (path, name, mime, move) => ask('save', { path, name: name || '', mime: mime || '', move }),
  view: saved => ask('view', saved.path ? { path: saved.path, mime: saved.mime } : { uri: saved.uri, mime: saved.mime }).catch(() => toast('No app on this phone opens that kind of file.')),
  share: what => ask('share', typeof what === 'string' ? { text: what } : what),
  open: url => ask('open', { url }).catch(() => toast('No browser on this phone.')),
  /** The address for a <video> or <audio> of what serve(path) answers. (Old WebViews can't play those from inside the app.) */
  stream: async path => +(navigator.userAgent.match(/Chrome\/(\d+)/) || [0, 999])[1] < 100 && native ? ask('stream', { path }) : '/~/' + path,
  copy: async (text, said) => { await ask('copy', { text }); toast(said || 'Copied') },
  paste: () => ask('paste'),
  /** Keeps the screen on. */
  awake: on => ask('awake', { on }),
  /** Android permissions, e.g. ['RECORD_AUDIO']: true when all were allowed. */
  allow: names => ask('allow', { names }),
  /** The same without asking the person. */
  allowed: names => ask('allow', { names, ask: false }),
}

/** Remembers a value on this phone. */
export const keep = {
  get(k, or) { try { const v = localStorage.getItem(k); return v == null ? or : JSON.parse(v) } catch (e) { return or } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)) },
}

// ---------------------------------------------------------------- screens

const stack = [], over = []

/** Shows a screen: go(screen({...})). */
export function go(s) {
  const top = stack[stack.length - 1]
  if (top) { top.classList.add('under'); s.classList.add('in') }
  stack.push(s)
  document.body.append(s)
  document.activeElement && document.activeElement.blur && document.activeElement.blur()
  return s
}
/** Starts over with this screen (tabs). */
export function home(s) {
  while (stack.length) leave(stack.pop())
  s.classList.remove('in')
  return go(s)
}
function leave(s) { s.remove(); s.left && s.left() }
/** What the phone's back button does; false when there's nowhere to go back to. */
export function back() {
  if (over.length) { over[over.length - 1].close(); return true }
  const s = stack[stack.length - 1]
  if (s && s.beforeBack && s.beforeBack()) return true
  if (stack.length < 2) return false
  leave(stack.pop())
  stack[stack.length - 1].classList.remove('under', 'in')
  stack[stack.length - 1].returned && stack[stack.length - 1].returned()
  return true
}

/** A screen. title, big (a main screen), actions, foot (stays at the bottom), tabs, flush (no padding or scrolling);
 *  through: what phone_app.py draws ("scene": true) shows behind it; left(): when it closes, returned(): when it shows again, beforeBack(): true stops the back button */
export function screen({ title, big, actions, foot, tabs, flush, through, left, returned, beforeBack }, ...children) {
  const heading = h('h1', title)
  const body = h('div.body', flush ? { class: 'flush' } : null, children)
  if (!foot && !tabs && !flush) body.classList.add('last')
  const s = h('section.screen',
    h('header.bar', big ? { class: 'big' } : null, big ? null : ib('arrow_back', 'Back', back), heading, actions),
    body, foot && h('footer.foot', foot), tabs)
  if (through) { s.classList.add('through'); scene() }
  return Object.assign(s, { body, heading, left, returned, beforeBack })
}
let seen
function scene() {
  document.documentElement.classList.add('scene')
  if (native || seen) return
  document.body.prepend(seen = h('img.the-scene'))      // (on a computer dev.py sends pictures)
  let n = 0
  const next = () => { seen.src = '/__scene?' + n++ }
  seen.onload = next
  seen.onerror = () => setTimeout(next, 500)
  next()
}
/** The bar at the bottom of a main screen: tabs([['Search','search',open], ...], 'Search') */
export const tabs = (list, now) => h('nav.tabs', list.map(([name, ic, f]) =>
  h('button', { class: name === now ? 'on' : '', onclick: () => name === now ? 0 : f() }, h('span', icon(ic)), name)))

function layer(el, mid, closed) {
  const shade = h('div.shade', { class: mid ? 'mid' : '', onclick: e => { if (e.target === shade) shade.close() } }, el)
  shade.close = v => { const i = over.indexOf(shade); if (i < 0) return; over.splice(i, 1); shade.remove(); closed && closed(v) }
  over.push(shade)
  document.body.append(shade)
  return shade
}
/** A panel from the bottom. Returns {close(value), done: promise, in: its content}. */
export function sheet(title, ...children) {
  let end
  const done = new Promise(r => end = r)
  const inner = h('div.in', children)
  const s = layer(h('div.sheet', title && h('div.title', title), inner), false, end)
  return { close: s.close, done, in: inner, el: s.firstChild }
}
/** A question: true or false. */
export function confirm(title, text, yes = 'OK', { no = 'Cancel', danger } = {}) {
  return new Promise(end => {
    const s = layer(h('div.dialog', h('div.title', title), h('div', text), h('div.buttons',
      no && h('button.button.plain', { onclick: () => s.close(false) }, no),
      h('button.button', { class: danger ? 'danger' : '', onclick: () => s.close(true) }, yes))), true, v => end(!!v))
  })
}
let toastNow
export function toast(text, ms) {
  toastNow && toastNow.remove()
  const t = toastNow = h('div.toast', { role: 'status' }, h('div', text))
  document.body.append(t)
  setTimeout(() => t.remove(), ms || Math.max(2400, String(text).length * 60))
}
/** Tells the person about an error, in one sentence, with the technical part a tap away. */
export function show(e) {
  if (e instanceof Problem && !e.details) return confirm(e.message, '', 'OK', { no: null })
  console.error(e)
  return confirm(e instanceof Problem ? e.message : 'Something went wrong.', h('details', h('summary.dim', 'Details'), h('div.mono.copyable', e.details || e.stack || String(e))), 'OK', { no: null })
}
window.addEventListener('unhandledrejection', e => { e.preventDefault(); show(e.reason) })
window.addEventListener('error', e => e.error && show(e.error))

export function ready() { document.documentElement.dataset.ready = '1' }        // (the tests wait for it)
export function broke(e) { ready(); show(e) }

// ---------------------------------------------------------------- pieces

export const ib = (name, label, onclick) => h('button.ib', { 'aria-label': label, title: label, onclick }, icon(name))
/** kind: tonal, plain, danger; add 'wide' or 'small' */
export const button = (text, onclick, { kind = '', icon: i, disabled } = {}) =>
  h('button.button', { class: kind, onclick, disabled: !!disabled }, i && icon(i), text)
export const card = (...children) => h('div.card', children)
export const pad = (...children) => h('div.card.pad.gap', children)
export const head = text => h('div.head', text)
/** A line in a card. icon or image, name, about, value (right side), end (element), onclick */
export function row({ icon: i, image, name, about, value, end, onclick }) {
  return h(onclick ? 'button.row' : 'div.row', { onclick },
    image ? h('span.badge', image) : i && h('span.badge', icon(i)),
    h('div.mid', h('div.name', name), about && h('div.dim', about)),
    value != null && h('span.value', value), end === undefined ? onclick && icon('chevron_right') : end)
}
/** A line with a switch. */
export function toggle(name, on, change, about) {
  const r = h('button.row', { role: 'switch', class: on ? 'on' : '', 'aria-checked': String(!!on), onclick() { on = !on; r.classList.toggle('on', on); r.setAttribute('aria-checked', String(on)); change(on) } },
    h('div.mid', h('div.name', name), about && h('div.dim', about)), h('span.switch'))
  return r
}
/** Two to four choices side by side. options: [[value, 'Label'], ...] */
export function segment(options, value, change) {
  const el = h('div.segment', options.map(([v, label]) => h('button', { class: v === value ? 'on' : '', onclick(e) {
    for (const b of el.children) b.classList.toggle('on', b === e.currentTarget)
    if (v !== value) { value = v; change(v) }
  } }, label)))
  return el
}
export const chip = (text, on, onclick, i) => h('button.chip', { class: on ? 'on' : '', onclick }, i && icon(i), text)
export const field = (label, el) => h('label.field', h('span', label), el)
export function input(value, change, props) {
  return h('input.input', { type: 'text', value: value == null ? '' : value, autocapitalize: 'none', autocomplete: 'off', spellcheck: false, enterKeyHint: 'done',
    oninput: e => change && change(e.target.value), onkeydown: e => { if (e.key === 'Enter') e.target.blur() }, ...props })
}
export const search = (placeholder, change, value) => h('div.search', icon('search'), input(value || '', change, { placeholder, type: 'search', enterKeyHint: 'search' }))
/** A number with − and +. */
export function stepper(value, change, { min = -Infinity, max = Infinity, step = 1, none } = {}) {
  const shown = v => none != null && v === min ? none : String(v)
  const set = v => { value = Math.min(max, Math.max(min, v)); i.value = shown(value); change(value) }
  const i = h('input', { type: 'text', inputMode: min < 0 ? 'text' : 'decimal', value: shown(value), enterKeyHint: 'done',
    onfocus: e => { e.target.value = value; e.target.select() },
    onkeydown: e => { if (e.key === 'Enter') e.target.blur() },
    oninput: e => { const v = parseFloat(e.target.value.replace(',', '.')); if (!isNaN(v) && v >= min && v <= max) { value = v; change(v) } },
    onblur: e => { i.value = shown(value) } })
  const round = v => Math.round(v * 1e6) / 1e6
  return h('div.stepper', ib('remove', 'Less', () => set(round(value - step))), i, ib('add', 'More', () => set(round(value + step))))
}
export function slider(value, change, { min = 0, max = 100, step = 1 } = {}) {
  return h('input.slider', { type: 'range', min, max, step, value, oninput: e => change(+e.target.value) })
}
/** A field that opens a list to choose from. options: strings or [value, 'Label', 'about'] */
export function picker(title, options, value, change, more = {}) {
  const label = v => { const o = options.find(o => (Array.isArray(o) ? o[0] : o) === v); return o ? (Array.isArray(o) ? o[1] : more.label ? more.label(o) : o) : v || more.empty || 'Choose' }
  const text = h('div', label(value))
  return h('button.input.pick', { onclick: async () => {
    const v = await choose(title, options, value, more)
    if (v !== undefined) { value = v; text.textContent = label(v); change(v) }
  } }, text, icon('keyboard_arrow_down'))
}
/** Choose from a list of any length (searchable from 12 on); undefined when closed. own: typed text counts too */
export async function choose(title, options, value, { own, label, search: want } = {}) {
  const list = options.map(o => Array.isArray(o) ? o : [o, label ? label(o) : o])
  const box = h('div.in.list')
  const s = sheet(title)
  let shown = 0, now = [], typed = ''
  const more = () => { for (const end = Math.min(now.length, shown + 60); shown < end; shown++) box.append(item(now[shown])) }
  const item = ([v, name, about]) => h('button.row', { class: v === value ? 'on' : '', onclick: () => s.close(v) },
    h('div.mid', h('div.name', name), about && h('div.dim', about)), v === value && icon('check'))
  const filter = q => {
    typed = q.trim()
    const words = typed.toLowerCase().replace(/_/g, ' ').split(/\s+/).filter(Boolean)
    const hay = o => (o[1] + ' ' + (typeof o[0] === 'string' ? o[0] : '') + ' ' + (o[2] || '')).toLowerCase().replace(/_/g, ' ')
    now = words.length ? list.filter(o => { const t = hay(o); return words.every(w => t.includes(w)) }) : list
    // (what starts with it comes first)
    if (words.length) now = now.map((o, i) => [o[1].toLowerCase().replace(/_/g, ' ').startsWith(words[0]) ? 0 : 1, i, o]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2])
    if (own && typed && !list.some(o => o[0] === typed)) now = [[typed, `Use “${typed}”`], ...now]
    box.textContent = ''; shown = 0; more(); box.scrollTop = 0
    if (!now.length) box.append(h('div.empty', 'Nothing found'))
  }
  box.addEventListener('scroll', () => { if (box.scrollTop + box.clientHeight > box.scrollHeight - 600) more() })
  if (want || own || list.length > 12) { s.el.insertBefore(search('Search', filter), s.in); s.el.style.height = '100%' }
  s.in.replaceWith(box)
  filter('')
  const at = list.findIndex(o => o[0] === value)
  if (at > 5) { while (shown <= at + 10 && shown < now.length) more(); box.children[at].scrollIntoView({ block: 'center' }) }
  return s.done
}
/** A bar that fills. set(0..1) or set(null) for "some time". */
export function progress(part) {
  const p = h('div')
  const el = h('div.progress', p)
  el.set = v => { el.classList.toggle('any', v == null); p.style.width = v == null ? '' : Math.round(v * 1000) / 10 + '%' }
  el.set(part)
  return el
}
export const empty = (i, title, text, ...more) => h('div.empty', icon(i), h('div.title', title), h('div', text), more.length ? h('div', { style: { marginTop: '20px', display: 'flex', justifyContent: 'center' } }, more) : null)
export const size = n => n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : n >= 1e6 ? (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + ' MB' : Math.ceil(n / 1e3) + ' KB'

// (Android 11's own WebView knows gap in grids only, not in rows)
{ const t = h('div', { style: { display: 'flex', flexDirection: 'column', rowGap: '1px', position: 'absolute' } }, h('div'), h('div'))
  document.documentElement.append(t)
  if (t.scrollHeight !== 1) document.documentElement.classList.add('nogap')
  t.remove() }

phone.on('copying', c => { toast(c ? `Opening ${c.name}: ${Math.round(c.part * 100)}%` : 'Opened', c ? 5000 : 800) })
ask('ready').catch(() => {})       // from here on the phone can send answers and events
