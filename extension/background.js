// Sends this browser's cookies to mediarvester: on browser start, every
// CONFIG.syncHours, and when asked from the popup.
//
// Talks to mediarvester with this browser's own mediarvester login (the
// Authelia session cookie), so there is no token to set up: be logged in to
// mediarvester in this browser, that is all.
//
// Only sites this browser is logged in to are sent, and the server merges
// them into the owner's file (?merge=true): a site you are logged out of here
// keeps whatever working login mediarvester already has for it.

import { CONFIG } from './config.js'
import { collectCookies, fingerprint, forLoggedInSites, siteLogins, toNetscape } from './cookies.js'

const ALARM = 'sync'
// Re-send an unchanged jar at least this often, so the server's file never
// drifts far from what the sites currently accept.
const RESEND_UNCHANGED_HOURS = 24

function schedule() {
  chrome.alarms.create(ALARM, { delayInMinutes: 1, periodInMinutes: CONFIG.syncHours * 60 })
}

chrome.runtime.onInstalled.addListener(() => {
  schedule()
  sync('install')
})
chrome.runtime.onStartup.addListener(() => {
  schedule()
  sync('startup')
})
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) sync('scheduled')
})

chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  if (message?.type === 'sync') {
    sync('manual').then(reply)
    return true
  }
  if (message?.type === 'state') {
    chrome.storage.local.get('state').then(({ state }) => reply(state ?? null))
    return true
  }
  return false
})

class NotLoggedIn extends Error {}

// redirect: "manual" -- an expired mediarvester session is a redirect to the
// login page, which must read as "log in", not as a successful HTML response.
async function call(path, init = {}) {
  const res = await fetch(new URL(path, CONFIG.server), { credentials: 'include', redirect: 'manual', ...init })
  if (res.type === 'opaqueredirect' || res.status === 401 || res.status === 403) throw new NotLoggedIn()
  if (!(res.headers.get('content-type') || '').includes('application/json')) throw new NotLoggedIn()
  const body = await res.json()
  if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`)
  return body
}

async function save(state) {
  const { state: previous } = await chrome.storage.local.get('state')
  const next = { ...(previous ?? {}), ...state, checkedAt: new Date().toISOString() }
  await chrome.storage.local.set({ state: next })
  await chrome.action.setBadgeText({ text: next.ok ? '' : '!' })
  await chrome.action.setBadgeBackgroundColor({ color: '#b45309' })
  return next
}

export async function sync(reason) {
  try {
    const all = await collectCookies()
    const browser = siteLogins(all)
    const cookies = forLoggedInSites(all, browser)
    if (!cookies.length) {
      return save({ ok: false, error: 'nothing', message: null, browser, reason })
    }
    const text = toNetscape(cookies)
    const hash = await fingerprint(text)

    const { state } = await chrome.storage.local.get('state')
    const lastSync = state?.syncedAt ? Date.parse(state.syncedAt) : 0
    const fresh = Date.now() - lastSync < RESEND_UNCHANGED_HOURS * 3600 * 1000
    if (reason !== 'manual' && state?.ok && state?.hash === hash && fresh) {
      return save({ ok: true, skipped: true, browser, reason })
    }

    const form = new FormData()
    form.append('file', new Blob([text], { type: 'text/plain' }), 'cookies.txt')
    const result = await call('/api/settings/cookies?merge=true', { method: 'POST', body: form })
    return save({
      ok: true,
      skipped: false,
      error: null,
      message: null,
      hash,
      syncedAt: new Date().toISOString(),
      browser,
      server: result.sites ?? {},
      reason,
    })
  } catch (e) {
    if (e instanceof NotLoggedIn) return save({ ok: false, error: 'login', message: null, reason })
    return save({ ok: false, error: 'failed', message: String(e?.message ?? e), reason })
  }
}
