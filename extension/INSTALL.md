# mediarvester cookies — browser extension

Keeps the cookies mediarvester uses for you up to date, so you no longer have
to export and upload a cookies file by hand.

Works in **Brave** and **Google Chrome** (and other Chromium browsers such as
Edge). Not in Safari or Firefox.

## What it does

- Every 6 hours, and each time the browser starts, it reads this browser's
  cookies for **YouTube, Google, Instagram and X/Twitter** — no other site —
  and sends them to the mediarvester it was downloaded from.
- It only sends the sites this browser is **logged in to**. A site you are
  logged out of here keeps whatever working login mediarvester already has.
- It uses your mediarvester login in this browser: no password or token to
  set up. If you are logged out of mediarvester, the icon shows a **!** and
  the popup tells you to log in.
- Nothing is sent anywhere else.

## Install

1. **Unzip** the downloaded file. You get a folder named
   `mediarvester-cookies`. Move it somewhere it can stay for good (for
   example your Documents folder): the browser loads the extension from that
   folder every time it starts, so **do not delete it** afterwards.
2. Open the extensions page:
   - Brave: type `brave://extensions` in the address bar.
   - Chrome: type `chrome://extensions` in the address bar.
3. Turn on **Developer mode** (switch in the top-right corner).
4. Click **Load unpacked** and select the `mediarvester-cookies` folder (the
   one that contains `manifest.json`).
5. Click the puzzle-piece icon in the toolbar and **pin** “mediarvester
   cookies”, so its icon stays visible.
6. Make sure you are **logged in to mediarvester** in this browser (open it
   once), and logged in to YouTube (and Instagram/X if you use them).
7. Click the extension's icon, then **Send now**. The table shows, for each
   site, whether this browser and mediarvester have a working login.

That's it: from now on it runs by itself.

## Safer for YouTube: send from a private window

When your browser and mediarvester share one YouTube session, YouTube keeps
rotating its cookies and can end that session. The fix yt-dlp recommends: log
in from a private window, send the cookies once, close the window. The
session is then used by mediarvester only, which keeps it fresh.

1. On the extensions page, click **Details** on “mediarvester cookies” and
   turn on **Allow in Private** (Chrome: **Allow in Incognito**). Once.
2. Open a private window and log in to YouTube there (and Instagram/X if you
   want them sent the same way). Stay logged in to mediarvester in your
   normal windows: the extension sends with that login.
3. In that private window, open `youtube.com/robots.txt` (so no YouTube page
   keeps using the session), click the extension's icon, then **Send from
   this private window**.
4. Close the private window. Don't log in to that account in a private
   window again.

The sites sent this way show as “private window” in the popup of your normal
windows, which no longer send them. Click **sync from here** next to one to
hand it back to your normal windows.

## Update

When mediarvester is updated, the popup says a new version is available.

1. Download the new zip from mediarvester's **Cookies** page.
2. Unzip it and replace the contents of your `mediarvester-cookies` folder
   with the new files (same folder, same place).
3. On `brave://extensions` (or `chrome://extensions`), click the **reload**
   arrow on the “mediarvester cookies” card.

## Remove

On the extensions page, click **Remove** on the “mediarvester cookies” card,
then delete the folder. Cookies already sent stay on mediarvester until you
upload new ones (or ask an admin to delete them).

## Good to know

- Chrome may show a notice about extensions in developer mode when it starts.
  It is expected for an extension that is not from the Chrome Web Store;
  close it (do not disable the extension).
- The extension needs the browser to be running to sync. If you don't use
  this browser for a while, mediarvester keeps the last cookies it received.
- The automatic sync reads the cookies of your normal windows only. A
  private window's cookies are sent only when you press **Send from this
  private window** in it (see above).
