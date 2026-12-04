import { CONFIG } from './config.js'

const SITE_NAMES = { youtube: 'YouTube', instagram: 'Instagram', x: 'X / Twitter' }
const $ = (id) => document.getElementById(id)

const escape = (text) =>
  String(text).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch])

function when(iso) {
  return iso ? new Date(iso).toLocaleString() : 'never'
}

function mark(value) {
  if (value === undefined) return '<span class="muted">—</span>'
  return value ? '<span class="ok">logged in</span>' : '<span class="warn">not a login</span>'
}

const siteList = (sites) => sites.map((s) => SITE_NAMES[s] ?? s).join(', ')

// Where this popup was opened: null for a normal window; for a private
// window, its cookie store id, or "blocked" when the extension may not read
// it ("Allow in Private" off).
async function privateStore() {
  const win = await chrome.windows.getCurrent()
  if (!win.incognito) return null
  const [tab] = await chrome.tabs.query({ active: true, windowId: win.id })
  const stores = await chrome.cookies.getAllCookieStores()
  const store = stores.find((s) => tab && s.tabIds.includes(tab.id))
  return store && store.id !== stores[0]?.id ? store.id : 'blocked'
}

let store = null // see privateStore()
let live = { browser: null, server: null } // read when the popup opens

function describe(state) {
  const loginError = `<span class="warn">You are not logged in to mediarvester in this browser.</span>
    Open it in a normal window, log in, then press “Send now”.`
  if (store) {
    if (!state) return 'Log in to the sites in this private window, then send them to mediarvester.'
    switch (state.error) {
      case 'login':
        return loginError
      case 'nothing':
        return `<span class="warn">Nothing to send:</span> this private window is not logged in to
          YouTube, Instagram or X.`
      case 'failed':
        return `<span class="warn">Sending failed:</span> ${escape(state.message)}`
    }
    const sent = Object.keys(state.browser ?? {}).filter((s) => state.browser[s])
    return `<span class="ok">Sent ${escape(siteList(sent))}.</span> Close this private window now. Your
      normal windows will no longer send ${sent.length > 1 ? 'these sites' : 'this site'}.`
  }
  if (!state) return 'Not sent yet.'
  switch (state.error) {
    case 'login':
      return loginError
    case 'nothing':
      return `<span class="warn">Nothing to send:</span> this browser is not logged in to
        YouTube, Instagram or X.`
    case 'failed':
      return `<span class="warn">Sending failed:</span> ${escape(state.message)}`
  }
  if (state.onlyPrivate) {
    const kept = Object.keys(state.privateSites ?? {})
    return `Nothing to send from here: ${escape(siteList(kept))} ${kept.length > 1 ? 'are' : 'is'} kept from a
      private window, and this browser is not logged in to the other sites.`
  }
  const last = `Last sent ${when(state.syncedAt)}`
  return state.skipped ? `${last}, nothing has changed since.` : `${last}.`
}

function render(state) {
  $('status').innerHTML = describe(state)
  const privateSites = state?.privateSites ?? {}
  const browser = live.browser ?? state?.browser ?? {}
  const server = live.server ?? state?.server ?? {}
  const sites = Object.keys({ ...server, ...browser, ...(store ? {} : privateSites) })
  const rows = sites
    .map((s) => {
      let here = mark(browser[s])
      if (!store && privateSites[s]) {
        here = `<span class="muted" title="Sent from a private window on ${escape(when(privateSites[s]))}">
          private window</span> <button class="link" data-release="${escape(s)}">sync from here</button>`
      }
      return `<tr><td>${escape(SITE_NAMES[s] ?? s)}</td><td>${here}</td><td>${mark(server[s])}</td></tr>`
    })
    .join('')
  $('sites').hidden = !rows
  $('sites').querySelector('tbody').innerHTML = rows
  // The tip is for whoever has not sent anything from a private window yet.
  if (!store) $('hint').hidden = Object.keys(privateSites).length > 0
  for (const button of document.querySelectorAll('[data-release]')) {
    button.addEventListener('click', () => release(button.dataset.release))
  }
}

async function run(message) {
  $('sync').disabled = true
  $('status').textContent = 'Sending…'
  try {
    const state = await chrome.runtime.sendMessage(message)
    if (state?.server) live.server = state.server
    if (state?.browser && store) live.browser = state.browser
    if (!store) live.browser = null // the state's own reading is fresher
    render(state)
  } finally {
    $('sync').disabled = false
  }
}

const send = () => run(store ? { type: 'sync', storeId: store } : { type: 'sync' })

async function release(site) {
  const name = SITE_NAMES[site] ?? site
  if (!confirm(`Send ${name} from this browser's normal windows again (every ${CONFIG.syncHours} h)? `
    + `It replaces the session you sent from a private window, as soon as this browser is logged in to ${name}.`)) return
  run({ type: 'release', site })
}

// What mediarvester holds now (best effort; the last send's answer otherwise).
async function readServer() {
  try {
    const res = await fetch(new URL('/api/settings/cookies', CONFIG.server), { credentials: 'include', redirect: 'manual' })
    if (res.ok && (res.headers.get('content-type') || '').includes('application/json')) {
      live.server = (await res.json()).sites ?? null
    }
  } catch {
    // Offline or not logged in: sending says so.
  }
}

// A newer mediarvester ships a newer extension: say so (best effort).
async function checkVersion() {
  try {
    const res = await fetch(new URL('/api/settings/version', CONFIG.server), { credentials: 'include', redirect: 'manual' })
    if (!res.ok) return
    const server = (await res.json()).version.replace(/^v/, '')
    const mine = chrome.runtime.getManifest().version
    if (/^\d+\.\d+\.\d+$/.test(server) && server !== mine) {
      $('update').hidden = false
      $('update').innerHTML = `mediarvester is at ${escape(server)}, this extension at ${escape(mine)}.
        <a href="${new URL('/cookies', CONFIG.server)}" target="_blank">Get the new version</a>.`
    }
  } catch {
    // Offline or not logged in: the status line already says so.
  }
}

async function init() {
  $('open').href = new URL('/cookies', CONFIG.server).toString()
  store = await privateStore()

  if (store === 'blocked') {
    store = null
    $('badge').hidden = false
    $('server').innerHTML = `<span class="warn">This extension cannot read private windows yet.</span>
      Open <b>${navigator.brave ? 'brave' : 'chrome'}://extensions</b>,
      click <b>Details</b> on “mediarvester cookies” and turn on <b>Allow in Private</b> (Chrome: “Allow in
      Incognito”), then open this again.`
    $('sync').hidden = true
    $('sites').hidden = true
    $('hint').hidden = true
    return
  }

  if (store) {
    $('badge').hidden = false
    $('here').textContent = 'This window'
    $('sync').textContent = 'Send from this private window'
    $('server').textContent = `Sends this private window's logins to ${CONFIG.server}, once.`
    $('hint').textContent = 'Sites sent from here are no longer sent by your normal windows, so the '
      + 'session lives only on mediarvester. Best for YouTube: log in here, open youtube.com/robots.txt, '
      + 'send, then close this window.'
  } else {
    $('server').textContent = `Sends to ${CONFIG.server}, every ${CONFIG.syncHours} h and on browser start.`
    $('hint').textContent = 'Safer for YouTube: open this from a private window to send a session only '
      + 'mediarvester uses (needs “Allow in Private”, see the Cookies page).'
  }
  $('sync').addEventListener('click', send)

  const [state, browser] = await Promise.all([
    chrome.runtime.sendMessage({ type: 'state' }),
    chrome.runtime.sendMessage({ type: 'inspect', storeId: store ?? undefined }),
    readServer(),
  ])
  live.browser = browser && !browser.error ? browser : null
  // In a private window the last *normal* run's outcome means nothing.
  render(store ? null : state)
  checkVersion()
}

init()
