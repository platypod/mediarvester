<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useSettingsStore } from '../stores/settings'
import CookiesDropZone from '../components/CookiesDropZone.vue'

const store = useSettingsStore()

const SITE_NAMES: Record<string, string> = { youtube: 'YouTube', instagram: 'Instagram', x: 'X / Twitter' }
const sites = computed(() => Object.entries(store.cookiesStatus.sites ?? {}))

const check = computed(() => (store.cookiesStatus.has_cookies ? store.cookiesStatus.last_check ?? null : null))
const checkClass = computed(() =>
  check.value && (!check.value.ok || check.value.logged_in_after === false) ? 'text-yellow-300' : 'text-gray-500',
)

onMounted(async () => {
  try {
    await store.fetchCookiesStatus()
  } catch {
    // Rendered via store.cookiesStatusError.
  }
})

async function handleFile(file: File) {
  await store.uploadCookies(file)
}

function formatDate(iso: string | null): string {
  if (!iso) return 'never'
  return new Date(iso).toLocaleString()
}
</script>

<template>
  <div class="p-6 max-w-xl space-y-6">
    <h1 class="text-xl font-semibold text-white">Cookies</h1>

    <!-- Why section -->
    <section class="bg-gray-800 rounded-lg p-5 space-y-3">
      <h2 class="text-sm font-medium text-gray-400 uppercase tracking-wider mb-1">Why might I need this?</h2>
      <p class="text-gray-400 text-sm leading-relaxed">
        Some content requires you to be logged in — age-restricted videos, members-only posts,
        private playlists, or content only visible to followers. When mediarvester tries to download
        these, the platform rejects the request.
      </p>
      <p class="text-gray-400 text-sm leading-relaxed">
        Uploading your browser cookies lets mediarvester impersonate your logged-in session,
        the same way yt-dlp does when run locally.
      </p>
      <p class="text-gray-400 text-sm leading-relaxed">
        YouTube videos are always tried <span class="text-gray-300">without</span> your cookies
        first; they are only used when YouTube asks for a login. Instagram and X use them every time.
      </p>
    </section>

    <!-- Browser extension -->
    <section class="bg-gray-800 rounded-lg p-5 space-y-3">
      <h2 class="text-sm font-medium text-gray-400 uppercase tracking-wider mb-1">
        Keep them in sync automatically
      </h2>
      <p class="text-gray-400 text-sm leading-relaxed">
        The <span class="text-gray-300 font-medium">mediarvester cookies</span> extension for
        <span class="text-gray-300">Brave</span> and <span class="text-gray-300">Chrome</span>
        sends this browser's YouTube, Google, Instagram and X cookies here every 6 hours and when
        the browser starts — no more exporting by hand. It only sends the sites you are logged in
        to, and uses your mediarvester login in that browser (nothing to configure). Not available
        for Safari or Firefox.
      </p>
      <a
        href="/api/extension/download"
        download
        class="inline-block bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium rounded px-4 py-2"
      >
        Download the extension (.zip)
      </a>
      <ol class="space-y-2 text-sm text-gray-400 list-decimal list-inside leading-relaxed">
        <li>
          <span class="text-gray-300">Unzip</span> it and move the
          <span class="text-gray-300 font-mono text-xs">mediarvester-cookies</span> folder somewhere
          it can stay — the browser loads the extension from it, so don't delete it afterwards.
        </li>
        <li>
          Open <span class="text-gray-300 font-mono text-xs">brave://extensions</span> (Brave) or
          <span class="text-gray-300 font-mono text-xs">chrome://extensions</span> (Chrome).
        </li>
        <li>Turn on <span class="text-gray-300">Developer mode</span> (top-right switch).</li>
        <li>
          Click <span class="text-gray-300">Load unpacked</span> and select the
          <span class="text-gray-300 font-mono text-xs">mediarvester-cookies</span> folder.
        </li>
        <li>Pin it from the puzzle-piece menu, so its icon stays in the toolbar.</li>
        <li>
          Be logged in to mediarvester and to YouTube (and Instagram/X if you use them) in that
          browser, then click the icon and <span class="text-gray-300">Send now</span>.
        </li>
      </ol>
      <div class="border-t border-gray-700 pt-3 space-y-2">
        <h3 class="text-sm font-medium text-gray-300">Safer for YouTube: send from a private window</h3>
        <p class="text-sm text-gray-400 leading-relaxed">
          When your browser and mediarvester share one YouTube session, YouTube keeps rotating its
          cookies and can end the session. Sent once from a private window that you then close,
          the session is used by mediarvester only (which keeps it fresh). Your normal windows
          then stop sending that site; the popup's
          <span class="text-gray-300">sync from here</span> gives it back to them.
        </p>
        <ol class="space-y-2 text-sm text-gray-400 list-decimal list-inside leading-relaxed">
          <li>
            On the extensions page, click <span class="text-gray-300">Details</span> on
            “mediarvester cookies” and turn on <span class="text-gray-300">Allow in Private</span>
            (Chrome: <span class="text-gray-300">Allow in Incognito</span>). Once.
          </li>
          <li>
            Open a private window and log in to YouTube there (and Instagram/X if you want them
            sent the same way). Stay logged in to mediarvester in your normal windows.
          </li>
          <li>
            In that window, open
            <span class="text-gray-300 font-mono text-xs">youtube.com/robots.txt</span>, click the
            extension's icon and <span class="text-gray-300">Send from this private window</span>.
          </li>
          <li>Close the private window. Don't log in to that account in a private window again.</li>
        </ol>
      </div>
      <p class="text-xs text-gray-500 leading-relaxed">
        To update it: download the new zip, replace the folder's contents with it, and click the
        reload arrow on the extension's card. The popup tells you when a new version is available.
        The zip also contains these instructions
        (<span class="font-mono">INSTALL.md</span>).
      </p>
    </section>

    <!-- How to export -->
    <section class="bg-gray-800 rounded-lg p-5 space-y-3">
      <h2 class="text-sm font-medium text-gray-400 uppercase tracking-wider mb-1">Or export them by hand</h2>
      <ol class="space-y-2 text-sm text-gray-400 list-decimal list-inside leading-relaxed">
        <li>
          Install a browser extension that exports cookies in Netscape format —
          <span class="text-gray-300 font-medium">Get cookies.txt LOCALLY</span>
          is a reliable option for
          <a href="https://chrome.google.com/webstore/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc"
             target="_blank" class="text-blue-400 hover:underline">Chrome</a>
          and
          <a href="https://addons.mozilla.org/firefox/addon/get-cookies-txt-locally/"
             target="_blank" class="text-blue-400 hover:underline">Firefox</a>.
        </li>
        <li>Make sure you are logged in to the platforms you want to download from.</li>
        <li>
          Click the extension icon and export cookies. Only the cookies for YouTube, Google,
          Instagram and X are kept — everything else in the file is discarded on upload and
          never stored.
        </li>
        <li>Drop the downloaded <span class="text-gray-300 font-mono text-xs">cookies.txt</span> file below.</li>
      </ol>
      <p class="text-xs text-yellow-600/80 pt-1">
        ⚠ Cookies grant access to your accounts. Only upload them to a mediarvester instance
        you control and trust.
      </p>
    </section>

    <!-- Upload -->
    <section class="bg-gray-800 rounded-lg p-5 space-y-4">
      <h2 class="text-sm font-medium text-gray-400 uppercase tracking-wider">Upload</h2>

      <!-- Status -->
      <div class="flex items-center gap-2 text-sm">
        <span
          class="w-2 h-2 rounded-full flex-shrink-0"
          :class="store.cookiesStatusError || store.cookiesStatus.logged_in === false ? 'bg-yellow-500' : (store.cookiesStatus.has_cookies ? 'bg-green-500' : 'bg-gray-600')"
        />
        <span v-if="store.cookiesStatusError" class="text-yellow-300">
          Cookie status unavailable — {{ store.cookiesStatusError }}
        </span>
        <span v-else-if="store.cookiesStatus.has_cookies && store.cookiesStatus.logged_in === false" class="text-yellow-300">
          Uploaded {{ formatDate(store.cookiesStatus.uploaded_at) }}, but this file is
          <strong>not a logged-in YouTube session</strong> (no LOGIN_INFO cookie, or it expired or
          was rotated). Downloads still work for public videos; export fresh cookies while
          signed in to YouTube for age-restricted or members-only ones.
        </span>
        <span v-else-if="store.cookiesStatus.has_cookies" class="text-gray-300">
          Cookies active — last uploaded {{ formatDate(store.cookiesStatus.uploaded_at) }}
        </span>
        <span v-else class="text-gray-500">No cookies uploaded yet</span>
      </div>

      <ul v-if="!store.cookiesStatusError && sites.length" class="text-xs space-y-1">
        <li v-for="[site, loggedIn] in sites" :key="site" class="flex items-center gap-2">
          <span class="w-1.5 h-1.5 rounded-full" :class="loggedIn ? 'bg-green-500' : 'bg-yellow-500'" />
          <span class="text-gray-300">{{ SITE_NAMES[site] ?? site }}</span>
          <span :class="loggedIn ? 'text-gray-500' : 'text-yellow-300'">
            {{ loggedIn ? 'logged in' : 'cookies present, but not a login' }}
          </span>
        </li>
      </ul>

      <div v-if="!store.cookiesStatusError && check" class="text-xs" :class="checkClass">
        Last automatic check {{ formatDate(check.checked_at + 'Z') }}:
        <template v-if="!check.ok">the test download failed with these cookies ({{ check.kind || 'unknown error' }}).</template>
        <template v-else-if="check.logged_in_after === false">
          the download worked, but YouTube <strong>rotated these cookies</strong> during it, so they
          are no longer a login. Export them again from a private window you then close.
        </template>
        <template v-else>a test download worked with these cookies.</template>
      </div>

      <CookiesDropZone @file="handleFile" />

      <div v-if="store.uploading" class="text-sm text-blue-400">Uploading…</div>
      <div v-else-if="store.uploadError" class="text-sm text-red-400">{{ store.uploadError }}</div>
      <div v-else-if="store.lastUpload" class="text-xs text-gray-400">
        Kept {{ store.lastUpload.kept }} cookie(s).
        <template v-if="store.lastUpload.dropped">
          Discarded {{ store.lastUpload.dropped }} from other sites
          ({{ store.lastUpload.dropped_domains.slice(0, 6).join(', ')
          }}{{ store.lastUpload.dropped_domains.length > 6 ? ', …' : '' }}).
        </template>
      </div>
    </section>
  </div>
</template>
