// Reading this browser's cookies and turning them into what mediarvester
// expects: a Netscape cookies file (the format yt-dlp reads), plus the same
// "is this a login?" test the server applies (services/cookies_health.py).

import { CONFIG } from './config.js'

// Every cookie of CONFIG.domains (subdomains included), de-duplicated.
// `storeId` picks a cookie store: omitted = the normal windows' cookies, a
// private window's store id = that private session's (see background.js).
export async function collectCookies(storeId) {
  const seen = new Map()
  for (const domain of CONFIG.domains) {
    for (const c of await chrome.cookies.getAll(storeId ? { domain, storeId } : { domain })) {
      seen.set(`${c.domain}\t${c.path}\t${c.name}`, c)
    }
  }
  return [...seen.values()].sort((a, b) =>
    `${a.domain}\t${a.path}\t${a.name}`.localeCompare(`${b.domain}\t${b.path}\t${b.name}`),
  )
}

const now = () => Date.now() / 1000

function live(cookies) {
  return cookies.filter((c) => c.session || !c.expirationDate || c.expirationDate > now())
}

function matches(cookieDomain, domain) {
  const d = cookieDomain.replace(/^\./, '').toLowerCase()
  return d === domain || d.endsWith('.' + domain)
}

// {site: logged in?} for each site that has any live cookie -- same rules as
// the server, which sends them in config.js.
export function siteLogins(cookies) {
  const result = {}
  for (const site of CONFIG.sites) {
    const names = new Set(
      live(cookies)
        .filter((c) => site.domains.some((d) => matches(c.domain, d)))
        .map((c) => c.name),
    )
    if (!names.size) continue
    const required = site.required.every((n) => names.has(n))
    const anyOf = !site.any_of.length || site.any_of.some((n) => names.has(n))
    result[site.name] = required && anyOf
  }
  return result
}

// Only the cookies of sites this browser is logged in to (a site's
// `companions` -- google.com for YouTube -- go along with it). The server
// merges them in and keeps what it has for every other site, so a site this
// browser is logged out of never overwrites a working login there.
export function forLoggedInSites(cookies, logins) {
  const domains = CONFIG.sites
    .filter((site) => logins[site.name])
    .flatMap((site) => [...site.domains, ...site.companions])
  return cookies.filter((c) => domains.some((d) => matches(c.domain, d)))
}

// Netscape format: domain, include-subdomains, path, secure, expiry, name,
// value. "#HttpOnly_" marks HttpOnly cookies (yt-dlp reads it); session
// cookies get expiry 0.
export function toNetscape(cookies) {
  const lines = ['# Netscape HTTP Cookie File', '# Exported by the mediarvester cookies extension', '']
  for (const c of cookies) {
    const domain = c.hostOnly ? c.domain.replace(/^\./, '') : c.domain.startsWith('.') ? c.domain : '.' + c.domain
    const expiry = c.session || !c.expirationDate ? 0 : Math.floor(c.expirationDate)
    lines.push(
      [
        (c.httpOnly ? '#HttpOnly_' : '') + domain,
        c.hostOnly ? 'FALSE' : 'TRUE',
        c.path,
        c.secure ? 'TRUE' : 'FALSE',
        String(expiry),
        c.name,
        c.value,
      ].join('\t'),
    )
  }
  return lines.join('\n') + '\n'
}

// Stable fingerprint of what would be sent, to skip re-sending the same jar.
export async function fingerprint(text) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('')
}
