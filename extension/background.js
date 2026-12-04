// Sends this browser's cookies to mediarvester, two ways:
//
// - From the normal windows: on browser start, every CONFIG.syncHours, and
//   on "Send now" in a normal window.
// - From a private window, once, on "Send now" in that window (it needs
//   "Allow in Private"). This is what yt-dlp recommends for YouTube: a
//   session your browser keeps using gets its cookies rotated, and YouTube
//   can end a session it sees used from two places. Logged in from a private
//   window that is then closed, the session lives only on mediarvester (whose
//   canary keeps it refreshed). A site sent that way is "kept from a private
//   window": the normal-window sync never sends it again, until the popup's
//   "Sync from this browser" hands it back.
//
// Talks to mediarvester with this browser's own mediarvester login (the
// Authelia session cookie of the normal windows -- this service worker runs
// there even for a private-window send), so there is no token to set up.
//
// Only sites logged in to are sent, and the server merges them into the
// owner's file (?merge=true): every other site keeps whatever mediarvester
// already has for it.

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
  const handlers = {
    // From the popup: a private window passes its cookie store.
    sync: () => (message.storeId ? sendPrivate(message.storeId) : sync('manual')),
    state: () => chrome.storage.local.get(['state', 'privateSites']).then(({ state, privateSites }) => ({
      ...(state ?? {}),
      privateSites: privateSites ?? {},
    })),
    // What a cookie store is logged in to right now, without sending.
    inspect: async () => siteLogins(await collectCookies(message.storeId)),
    // "Sync from this browser": the normal-window sync takes the site back.
    release: async () => {
      const privateSites = await getPrivateSites()
      delete privateSites[message.site]
      await chrome.storage.local.set({ privateSites })
      return sync('manual')
    },
  }
  const handler = handlers[message?.type]
  if (!handler) return false
  handler().then(reply, (e) => reply({ ok: false, error: 'failed', message: String(e?.message ?? e) }))
  return true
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

function upload(text) {
  const form = new FormData()
  form.append('file', new Blob([text], { type: 'text/plain' }), 'cookies.txt')
  return call('/api/settings/cookies?merge=true', { method: 'POST', body: form })
}

async function getPrivateSites() {
  return (await chrome.storage.local.get('privateSites')).privateSites ?? {}
}

async function save(state) {
  const { state: previous } = await chrome.storage.local.get('state')
  const next = { ...(previous ?? {}), ...state, checkedAt: new Date().toISOString() }
  await chrome.storage.local.set({ state: next })
  await chrome.action.setBadgeText({ text: next.ok ? '' : '!' })
  await chrome.action.setBadgeBackgroundColor({ color: '#b45309' })
  return { ...next, privateSites: await getPrivateSites() }
}

function failure(e, reason) {
  if (e instanceof NotLoggedIn) return save({ ok: false, error: 'login', message: null, reason })
  return save({ ok: false, error: 'failed', message: String(e?.message ?? e), reason })
}

// The normal windows' cookies, minus the sites kept from a private window.
export async function sync(reason) {
  try {
    const privateSites = await getPrivateSites()
    const all = await collectCookies()
    const browser = siteLogins(all)
    const sendable = Object.fromEntries(Object.entries(browser).filter(([site]) => !privateSites[site]))
    const cookies = forLoggedInSites(all, sendable)
    if (!cookies.length) {
      // Every login mediarvester has comes from a private window: nothing to
      // do here, and nothing wrong either.
      if (Object.keys(privateSites).length) {
        return save({ ok: true, skipped: true, onlyPrivate: true, error: null, message: null, browser, reason })
      }
      return save({ ok: false, onlyPrivate: false, error: 'nothing', message: null, browser, reason })
    }
    const text = toNetscape(cookies)
    const hash = await fingerprint(text)

    const { state } = await chrome.storage.local.get('state')
    const lastSync = state?.syncedAt ? Date.parse(state.syncedAt) : 0
    const fresh = Date.now() - lastSync < RESEND_UNCHANGED_HOURS * 3600 * 1000
    if (reason !== 'manual' && state?.ok && state?.hash === hash && fresh) {
      return save({ ok: true, skipped: true, onlyPrivate: false, error: null, message: null, browser, reason })
    }

    const result = await upload(text)
    return save({
      ok: true,
      skipped: false,
      onlyPrivate: false,
      error: null,
      message: null,
      hash,
      syncedAt: new Date().toISOString(),
      browser,
      server: result.sites ?? {},
      reason,
    })
  } catch (e) {
    return failure(e, reason)
  }
}

// One private window's cookies, once; the sites sent are then kept from a
// private window. Errors are returned to the popup and not stored: they
// concern that window only, not the scheduled sync the badge reports on.
export async function sendPrivate(storeId) {
  try {
    const all = await collectCookies(storeId)
    const logins = siteLogins(all)
    const cookies = forLoggedInSites(all, logins)
    if (!cookies.length) return { ok: false, error: 'nothing', private: true, browser: logins }
    const result = await upload(toNetscape(cookies))
    const now = new Date().toISOString()
    const privateSites = await getPrivateSites()
    for (const [site, loggedIn] of Object.entries(logins)) if (loggedIn) privateSites[site] = now
    await chrome.storage.local.set({ privateSites })
    // The normal-window sync now leaves those sites out: its next run must
    // not be skipped as "unchanged", nor report a stale server column.
    return save({ ok: true, skipped: false, error: null, message: null, hash: null, privateSentAt: now,
      server: result.sites ?? {}, reason: 'private' }).then((s) => ({ ...s, private: true, browser: logins }))
  } catch (e) {
    if (e instanceof NotLoggedIn) return { ok: false, error: 'login', private: true }
    return { ok: false, error: 'failed', message: String(e?.message ?? e), private: true }
  }
}
