import { CONFIG } from './config.js'

const SITE_NAMES = { youtube: 'YouTube', instagram: 'Instagram', x: 'X / Twitter' }
const $ = (id) => document.getElementById(id)

function when(iso) {
  return iso ? new Date(iso).toLocaleString() : 'never'
}

function mark(value) {
  if (value === undefined) return '<span class="muted">—</span>'
  return value ? '<span class="ok">logged in</span>' : '<span class="warn">not a login</span>'
}

const escape = (text) =>
  String(text).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch])

function describe(state) {
  if (!state) return 'Not sent yet.'
  switch (state.error) {
    case 'login':
      return `<span class="warn">You are not logged in to mediarvester in this browser.</span>
        Open it, log in, then press “Send now”.`
    case 'nothing':
      return `<span class="warn">Nothing to send:</span> this browser is not logged in to
        YouTube, Instagram or X.`
    case 'failed':
      return `<span class="warn">Sending failed:</span> ${escape(state.message)}`
  }
  const last = `Last sent ${when(state.syncedAt)}`
  return state.skipped ? `${last} — nothing has changed since.` : `${last}.`
}

function render(state) {
  $('status').innerHTML = describe(state)
  const sites = { ...(state?.server ?? {}), ...(state?.browser ?? {}) }
  const rows = Object.keys(sites)
    .map(
      (s) => `<tr><td>${escape(SITE_NAMES[s] ?? s)}</td><td>${mark(state.browser?.[s])}</td>
      <td>${mark(state.server?.[s])}</td></tr>`,
    )
    .join('')
  $('sites').hidden = !rows
  $('sites').querySelector('tbody').innerHTML = rows
}

async function send() {
  $('sync').disabled = true
  $('status').textContent = 'Sending…'
  try {
    render(await chrome.runtime.sendMessage({ type: 'sync' }))
  } finally {
    $('sync').disabled = false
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

$('server').textContent = `Sends to ${CONFIG.server}, every ${CONFIG.syncHours} h and on browser start.`
$('open').href = new URL('/cookies', CONFIG.server).toString()
$('sync').addEventListener('click', send)
chrome.runtime.sendMessage({ type: 'state' }).then(render)
checkVersion()
