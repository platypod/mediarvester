import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '../api/client'

export interface CookiesCheck {
  ok: boolean
  checked_at: string
  logged_in_after: boolean | null
  kind: string | null
}

interface CookiesStatus {
  has_cookies: boolean
  uploaded_at: string | null
  // Is the file a logged-in YouTube session right now? null without a file.
  logged_in?: boolean | null
  // {youtube|instagram|x: logged in?} for each site the file holds cookies for.
  sites?: Record<string, boolean>
  // Latest canary probe made with these cookies (null until the first run).
  last_check?: CookiesCheck | null
}

// What the latest upload kept: only YouTube/Google/Instagram/X cookies are stored.
export interface CookiesUploadResult {
  kept: number
  dropped: number
  dropped_domains: string[]
}

interface VersionInfo {
  version: string
  github_url: string
}

export interface CanaryStatus {
  ok: boolean | null
  checked_at: string | null
  kind: string | null
}

export interface ServiceStatus {
  degraded: boolean
  detected_since: string | null
  recent_failures: number
  canary: CanaryStatus
}

export const useSettingsStore = defineStore('settings', () => {
  const user = ref<string>('anonymous')
  const isAdmin = ref<boolean>(false)
  const jellyfinEnabled = ref<boolean>(false)
  const cookiesStatus = ref<CookiesStatus>({ has_cookies: false, uploaded_at: null })
  const cookiesStatusError = ref('')
  const uploading = ref(false)
  const uploadError = ref('')
  const lastUpload = ref<CookiesUploadResult | null>(null)
  const version = ref<string>('dev')
  const githubUrl = ref<string>('https://github.com/platypod/mediarvester')
  const serviceStatus = ref<ServiceStatus>({
    degraded: false,
    detected_since: null,
    recent_failures: 0,
    canary: { ok: null, checked_at: null, kind: null },
  })

  async function fetchMe() {
    const data = await api.get<{ user: string; is_admin: boolean; jellyfin_enabled: boolean }>('/api/settings/me')
    user.value = data.user
    isAdmin.value = data.is_admin
    jellyfinEnabled.value = data.jellyfin_enabled
  }

  async function fetchVersion() {
    const data = await api.get<VersionInfo>('/api/settings/version')
    version.value = data.version
    githubUrl.value = data.github_url
  }

  async function fetchCookiesStatus() {
    cookiesStatusError.value = ''
    try {
      cookiesStatus.value = await api.get<CookiesStatus>('/api/settings/cookies')
    } catch (e: unknown) {
      cookiesStatusError.value = e instanceof Error ? e.message : 'Failed to fetch cookies status.'
      throw e
    }
  }

  async function uploadCookies(file: File): Promise<void> {
    uploading.value = true
    uploadError.value = ''
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await fetch('/api/settings/cookies', {
        method: 'POST',
        credentials: 'include',
        body: form,
      })
      if (!res.ok) {
        const body = await res.json().catch(() => ({}))
        throw new Error(body.detail ?? `HTTP ${res.status}`)
      }
      const body = await res.json()
      cookiesStatus.value = body
      lastUpload.value = { kept: body.kept, dropped: body.dropped, dropped_domains: body.dropped_domains }
      cookiesStatusError.value = ''
    } catch (e: unknown) {
      uploadError.value = e instanceof Error ? e.message : 'Upload failed.'
      throw e
    } finally {
      uploading.value = false
    }
  }

  // Something is wrong with this user's YouTube cookies: not (or no longer) a
  // login, or the latest automatic check failed with them. Null when fine.
  const cookiesProblem = computed<string | null>(() => {
    const c = cookiesStatus.value
    if (!c.has_cookies || c.sites?.youtube === undefined) return null
    if (c.sites.youtube === false) return 'not_logged_in'
    if (c.last_check?.logged_in_after === false) return 'rotated'
    if (c.last_check && !c.last_check.ok) return 'check_failed'
    return null
  })

  async function fetchServiceStatus() {
    try {
      serviceStatus.value = await api.get<ServiceStatus>('/api/settings/service-status')
    } catch {
      // Non-critical — leave the last-known status rather than surfacing an error banner for this.
    }
  }

  return {
    user,
    isAdmin,
    jellyfinEnabled,
    cookiesStatus,
    cookiesStatusError,
    cookiesProblem,
    uploading,
    uploadError,
    lastUpload,
    version,
    githubUrl,
    serviceStatus,
    fetchMe,
    fetchCookiesStatus,
    fetchVersion,
    fetchServiceStatus,
    uploadCookies,
  }
})
