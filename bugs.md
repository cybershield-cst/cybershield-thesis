# Bugs, edge cases and flakes

Found by reading the code on `main` (commit `bfcf9ec`, December 2026). None of these was
run or reproduced; each entry says how to reproduce it from the code. Line numbers are
from that commit.

**Severity**
- **P1**: a real user can lose access, data or downloads, or gets stuck with no way forward.
- **P2**: wrong or misleading behaviour that a user will notice.
- **P3**: polish, rare edge cases, or a risk to the tests.

---

## Summary

| # | Sev | Area | Problem |
|---|-----|------|---------|
| 1 | P1 | Share (recipient) | Refreshing the page, or the phone reloading the tab, loses the link: "This link is incomplete" |
| 2 | P1 | Share (recipient) | A download that fails on the network still uses up one of the recipient's downloads |
| 3 | P1 | Share (recipient) | "Download all": the browser can block files after the first, and the downloads are still used up |
| 4 | P1 | Register | Leaving the 2FA setup screen early locks the new account out for good |
| 5 | P1 | Turnstile | When the bot check fails, the button stays enabled, but the server always rejects the request |
| 6 | P1 | Upload | A slow upload is marked FAILED after 1 hour even while it's still running; the dashboard polls every 2 s meanwhile |
| 7 | P2 | Share (sender) | "Release originals" doesn't give back proof downloads, and fails entirely once every proof is downloaded |
| 8 | P2 | Share (sender) | A 30-day expiry fails when the user's clock is ahead of the server's |
| 9 | P2 | Share (recipient) | An older emailed code fails after "Send a new code" and counts toward the lockout |
| 10 | P2 | Share (recipient) | Pasting a code with a space or dash in it fails the form check |
| 11 | P2 | Share (recipient) | A gallery requests every preview at once (up to 1000 requests) |
| 12 | P2 | Share (recipient) | The blob URL is revoked straight after the click, which can cancel downloads in Safari and Firefox |
| 13 | P2 | Share (recipient) | If the code is accepted but the file list fails to load, the code is used up and the recipient is stuck |
| 14 | P2 | Errors | Several 503 and 502 errors are shown as "the system is under high load" |
| 15 | P2 | Errors | Raw validation messages reach users (file too big, empty file, truncated link) |
| 16 | P2 | Dashboard | `prompt()` and `confirm()` do nothing in some in-app browsers |
| 17 | P2 | Upload | A long upload can outlast the session, so `/complete` gets a 401 and the file is orphaned |
| 18 | P2 | Login | Expired or used-up 2FA step: the error appears, but the user stays on step 2 |
| 19 | P2 | Login | A TOTP code from a phone clock running ahead blocks the next few correct codes |
| 20 | P2 | Rename | Removing a file's extension in a rename turns off its image handling |
| 21 | P2 | Share (recipient) | Anyone holding the link can lock out the real recipient for 15 minutes |
| 22 | P3 | Share (sender) | A gallery defaults to "Proofs", so a folder without images fails to share |
| 23 | P3 | Share (sender) | "Copy link" fails silently, and "Copied" never resets |
| 24 | P3 | Auth | Redirects to login lose the page the user was on |
| 25 | P3 | Reset password | Upper-casing in `onChange` moves the cursor and can duplicate letters on Android |
| 26 | P3 | Login / register | Two login tabs at once get "Verification attempt already in progress" |
| 27 | P3 | Downloads | Whole files are held in memory on the server and in the browser |
| 28 | P3 | Tests | `test_keystore_entries_expire` depends on a 200 ms timing margin |
| 29 | P3 | Turnstile | Headers that are worth checking if the bot check fails for more testers |
| 30 | P2 | Account | Changing the password to the current one uses up the authenticator code |
| 31 | P2 | Account | Password and code checks on account pages have no attempt limit |
| 32 | P3 | Admin | A `user_id` that isn't a UUID gives a 500, and a differently-cased UUID gets past the self-protection check |
| 33 | P3 | Admin | A failed session revocation puts the raw exception text in the response |
| 34 | P3 | Folders | Deleting a folder while a file is being uploaded into it gives a 500 |
| 35 | P3 | Trace | Unsaved trace results live only in API memory, so a deploy loses them |
| 36 | — | Trace | *Withdrawn: abandoned trace uploads are already cleaned up* |
| 37 | P3 | Database | Migrations are kept in two folders that have already drifted apart |

---

## P1

### 1. Refreshing the share page loses the link
`frontend/src/app/share/page.tsx:290-298`

The token is read from `#…` once and then removed from the URL with
`history.replaceState(null, "", "/share/")`. It is kept only in React state.

**Reproduce:** open a share link, tap "Email me a code", switch to the mail app to read the
code. On Android or iOS the browser often reloads the tab when you come back. Pulling down
to refresh does the same. The page then shows *"This link is incomplete. Ask the sender to
send it again."* The original email still works, but users don't think to tap it again.

**Fix:** keep the token in `sessionStorage` (scoped to the tab, and gone when the tab
closes) and read it from there when the hash is empty. Or leave the hash in place until the
downloads step.

### 2. A failed download still uses up a download
`backend/app/modules/sharing/router.py:872-884`

`_reserve_download_quota` takes one download before the copy is built. It is refunded only
when *building* the copy fails, not when the *transfer* fails. On a slow mobile connection
(the screenshot shows 37 KB/s), a 50 MB file that drops halfway, or a user who closes the
tab, loses that download. With `max_downloads = 1`, the recipient is locked out of the file.

**Fix (from simplest):** refund when the client reports a failure (weak). Or give a short
retry window: one token per reservation, so a second request for the same file within N
minutes doesn't count again. Or count the download only once the response has been fully
sent (a `StreamingResponse` with a completion callback).

### 3. "Download all" can lose files and still use up their downloads
`frontend/src/app/share/page.tsx:352-372`, `frontend/src/lib/api.ts:57-64`

Every file in a loop triggers a separate `a.click()` download. Chrome asks *"This site
is trying to download multiple files"*. If the user refuses, or ignores the prompt, the
later saves are dropped silently, but each `/shares/download` call has already used up
that file's download (see #2). iOS Safari has its own trouble with downloading many blobs
one after another.

**Fix:** zip the files on the server (one request, one download), or download one file per
user tap. At minimum, tell users before they start that downloads are counted.

### 4. Leaving the 2FA setup screen locks the account out
`frontend/src/app/register/page.tsx:101-142`, `backend/app/modules/auth/router.py:161-197`

The account is created first, and the TOTP secret, recovery codes and recovery key are
shown **once**. If the user refreshes, presses Back, closes the tab, or the phone reloads
the tab while they're in their authenticator app (same cause as #1), all of it is gone.
The account then exists, but nobody can sign in to it (no TOTP code), and the password
can't be reset (no recovery key). Registering again gives *"Email already registered"*.

There is also no check that the user scanned the QR code correctly. A mistyped manual key
gives the same lockout.

**Fix:** require a valid 6-digit code before the account becomes active (an unconfirmed
account can be registered again or deleted after a timeout). Add a `beforeunload` warning
while the setup screen is open.

### 5. When the bot check fails, the button stays enabled, but submitting always fails
`frontend/src/components/Turnstile.tsx:268-279`, `backend/app/security/turnstile.py:77-81`

`canSubmit = token !== null || failed`. After a load or challenge error, the button is
enabled and the text says *"You can still try to continue"*. The backend then answers
400 *"Missing or invalid bot verification token (Turnstile)"*, so the user sees a second,
technical error. This is what the tester in the screenshot hit (the challenge failed on
their device).

**Fix:** after a challenge error, keep the button disabled and offer a "Retry check" that
calls `turnstile.reset()`. Or keep it enabled but change the text so it doesn't promise the
request will work. Either way, map the 400 to plain wording ("We couldn't confirm you're
not a bot. Turn off VPN or ad blockers and reload.").

### 6. A slow upload is marked FAILED while it's still running
`backend/app/maintenance.py:21, 48-55`, `frontend/src/app/dashboard/components/useDashboardData.ts:25-31`

*(Corrected: the first version of this entry said nothing cleans up abandoned uploads.
`maintenance.run_cleanup` does, every 5 minutes.)*

The cleanup marks any `PROCESSING` file older than 1 hour **by `created_at`** as `FAILED`
and deletes its raw upload. `created_at` is set when the upload *starts*. A 100 MB file at
mobile speeds can take longer than an hour, so a running upload gets failed underneath the
user, and `/complete` then answers with the status `FAILED`. Meanwhile, while any
`PROCESSING` row exists, `useProcessingPolling` reloads folders and files every 2 s, even
in a hidden tab.

**Fix:** count staleness from the moment the upload finished (`/complete`), or allow
uploads that haven't completed much longer than ones waiting on the worker. Stop polling
when `document.hidden` is true, and back off over time.

---

## P2

### 7. "Release originals" doesn't give back downloads used on proofs
`backend/app/modules/sharing/router.py:447-464`

Proofs and originals share `download_count`. A client who downloaded all 3 proofs has 0
downloads left when the sender releases the originals. The sender has to notice this and
raise the limit by hand.

It's worse than that: within 5 minutes of the last proof download,
`maintenance.run_cleanup` marks the share EXPIRED and destroys every file's wrapped key,
so "Release originals" delivers nothing at all.

**Fix:** when a share switches from proof to original, reset `download_count` to 0, and
don't treat a proof share as used up in the cleanup (it still expires on its date).

### 8. A 30-day expiry fails when the user's clock is ahead
`frontend/src/components/SharePanel.tsx:61`, `backend/app/modules/sharing/router.py:228-233`

The client works out `expires_at = Date.now() + days * 86400000`. The server rejects
anything over `now + 30 days`. Choosing 30 days fails with *"expires_at must be within 30
days"* when the device clock is even 1 second ahead of the server's. A badly set clock
breaks shorter expiries too.

**Fix:** send `expires_in_days` and work out the time on the server, or allow a few minutes
of slack and clamp to the limit.

### 9. An older code fails after "Send a new code" and counts toward the lockout
`backend/app/modules/sharing/router.py:662-756`

Every `/claim` replaces `otp_hash`. Emails can arrive late or out of order, and users
often type the first code they see. Each such attempt fails with "Invalid code" and counts
toward the share-wide limit of 10 failures, after which the share is locked for 15 minutes.

**Fix:** accept the previous code until it expires (keep two hashes). Or say in the error
that only the most recent code works.

### 10. Pasting a code with a space or dash fails the form check
`frontend/src/app/share/page.tsx:84-93`

The share code input is uncontrolled, with `maxLength={6}` and `pattern="\d{6}"`. Pasting
`123 456` or `123-456` (a common way to format codes in mail apps) is cut to `123 45` and
fails the browser's own form check. The login page already strips non-digits
(`login/page.tsx:163`); the share page doesn't.

**Fix:** use the same controlled input as the login page, which strips anything that isn't
a digit.

### 11. A gallery requests every preview at once
`frontend/src/app/share/page.tsx:417-453`

Each `GalleryItemCard` sends `POST /shares/preview` as soon as it mounts. A gallery can
hold up to `MAX_GALLERY_ITEMS = 1000` files, and every preview means a watermark render on
the server. A large gallery opened on mobile gets throttled requests, failed thumbnails
(and a failed thumbnail is never retried), and a heavy load on the API.

**Fix:** start each request only when its card scrolls into view (`IntersectionObserver`),
allow a few requests at a time, and retry once.

### 12. Revoking the blob URL straight away can cancel downloads
`frontend/src/lib/api.ts:57-64`

`URL.revokeObjectURL(url)` runs in the same tick as `a.click()`. Firefox and Safari have
been known to cancel the download, or save an empty file, when the URL is revoked before
the download starts. Combined with #2, the recipient loses a download.

**Fix:** `setTimeout(() => URL.revokeObjectURL(url), 60_000)`.

### 13. Code accepted but the file list fails: the code is used up and the recipient is stuck
`frontend/src/app/share/page.tsx:325-339`

`verify` sets `downloadToken` and then calls `/shares/items`. If that second call fails
(network, 502), `items` stays `null` and the page stays on the code step. The code has
already been used, so typing it again gives *"Code expired, request a new one"*.

**Fix:** when the download token is set but the items failed to load, show "Retry loading
files" and call `/shares/items` again with the same token.

### 14. Configuration and dependency errors are shown as "high load"
`frontend/src/lib/api.ts:19-26`

Every 502 and 503 becomes *"The system is currently experiencing high load"*. That
includes:
- 503 *"Bot verification is not configured"* (a deployment mistake);
- 502 when Turnstile siteverify is unreachable;
- 502 *"Could not send the code, try again"* (Resend failed);
- 503 *"Too many uploads are processing"*;
- 503 *"Your copy could not be prepared"*.

Testers will report "the site is slow" when the cause is something else.

**Fix:** show `detail` when the backend sent one. Use the generic text only for proxy-level
502 and 503 responses that have no JSON body.

### 15. Raw validation messages reach users
`frontend/src/lib/api.ts:15`, plus the Pydantic models

- An upload over 100 MB gives *"Input should be less than or equal to 104857600"*. An empty
  file gives *"Input should be greater than 0"*. The size can be checked on the client before
  calling `POST /transfers`.
- A share link cut short in an email (under 20 characters) gives *"String should have at
  least 20 characters"*. Trailing punctuation copied with the link (`…xyz).`) gives 410
  "link invalid". Trim `.`, `)` and `>` from the end of the token, and treat a 422 there as
  "This link is incomplete".
- A file name over 255 characters gives a raw 422.

### 16. `prompt()` and `confirm()` do nothing in some in-app browsers
`frontend/src/app/dashboard/page.tsx:28-63`, `frontend/src/components/SharePanel.tsx:370-390`

New folder, rename, delete, revoke, new link and release all rely on `window.prompt` or
`window.confirm`. Some Android WebViews and in-app browsers (Instagram, some mail apps)
return `null` or `false` without showing anything, so the button appears to do nothing.
The tester's screenshot looks like an in-app browser.

**Fix:** use in-page dialogs (`<dialog>`).

### 17. A long upload can outlast the session
`frontend/src/app/dashboard/components/useUploadManager.ts:30-60`, `backend/app/modules/auth/tokens.py:20`

The session lasts 1 hour and is extended only by API calls. The upload PUT goes straight to
MinIO, so it doesn't count. A 100 MB file at mobile speeds can take over an hour. The
`/complete` call then gets 401, the user is sent to `/login`, and the file stays
`PROCESSING` (#6). The upload list is also lost.

**Fix:** call `/auth/session/refresh` from time to time while an upload is running
(the endpoint exists, but nothing calls it). Keep the list of pending
`package_id`s so `/complete` can be retried after signing in again.

### 18. Expired or used-up 2FA step leaves the user on step 2
`frontend/src/app/login/page.tsx:55-64`

After 5 minutes, or 3 wrong codes, the backend replies 401 *"Login expired…"* or *"Too
many invalid attempts… sign in again"*. The page shows the message but stays on the code
step, and every later attempt fails the same way until the user notices the "Back" button.

**Fix:** on those 401s, `setMfaToken(null)` and show the message on step 1.

### 19. A phone clock running ahead blocks the next few correct codes
`backend/app/modules/auth/router.py:147-158`, `326-333`

Codes from 2 steps either side are accepted, and `totp_last_step` saves the highest step
used. If a phone 60 s fast signs in with step `current+2`, the correct codes for `current`
and `current+1` from another device (or the same phone once its clock is fixed) are
rejected for about a minute with *"Code already used"*. They also count as MFA failures.

**Fix:** don't count a "Code already used" reply as an MFA failure. Optionally narrow the
window to ±1 step.

### 20. Removing a file's extension in a rename turns off its image handling
`backend/app/modules/transfers/router.py:104-107`, `231-243`; `sharing/router.py:71`

`is_image`, proof eligibility, the MIME type and the watermark decision all come from the
file name. Renaming `photo.jpg` to `photo` (a common edit) makes it a non-image: active
proof shares and previews break, and new copies are delivered without a watermark.

**Fix:** store the detected type when the file is uploaded, and keep (or block changing)
the extension on rename.

### 21. Anyone holding the link can lock out the real recipient
`backend/app/security/keystore.py:406-430`

10 wrong codes, typed by anyone who has the link, lock the share for 15 minutes. The
resend cap (5 per 15 minutes) is also shared by everyone using the link. A forwarded link,
or a curious colleague, can block the real recipient. This is a trade-off rather than a
bug, but the recipient sees only *"Share is temporarily locked"* with no wait time
(`Retry-After` is set but not shown).

**Fix:** show the remaining wait time. Consider limiting by IP address as well as by share.

---

## P3

### 22. A gallery defaults to "Proofs"
`frontend/src/components/SharePanel.tsx:330`. Sharing a folder of PDFs fails with *"No
shareable watermarked images in this folder"* until the user switches to "Full originals".
Default to `original` when the folder has no images, or explain why in the error.

### 23. "Copy link" fails silently, and "Copied" never resets
`frontend/src/components/SharePanel.tsx:86-92`. `navigator.clipboard` can be missing or can
reject (HTTP pages, older iOS, some WebViews). That rejection isn't caught, so the button
does nothing and there is no fallback (select the text). After one copy, the button says
"Copied" for good. `RecoveryCodes.tsx` already resets it after 2 s; do the same here.

### 24. Redirects to login lose the page the user was on
`useDashboardData.ts:178`, `settings/page.tsx:41`, `reports/page.tsx:48`, `trace/page.tsx:20`,
`account/page.tsx:26`, `login/page.tsx:62`. After the session expires, the user always
lands on `/dashboard` (root folder) after signing in again. Pass `?next=` (same-origin
paths only).

### 25. Upper-casing in `onChange` moves the cursor and can duplicate letters
`frontend/src/app/reset-password/page.tsx:41-43`, `106-108`. Setting `e.target.value` on
an uncontrolled input moves the cursor to the end (editing the middle of a 30-character
recovery key is painful). With some Android keyboards it can repeat letters while you
type. Use CSS `text-transform: uppercase` and upper-case the value on submit. The backend
normalises it anyway (`_normalise_recovery`).

### 26. Two login tabs at once get "Verification attempt already in progress"
`backend/app/security/keystore.py:228-240`. `mfa_guard` holds a lock per account for 5 s
around `/login` (which includes the slow key derivation). A second tab, or a password
manager that submits as the user presses Enter, gets a 429. The text says to retry, but
nothing retries automatically. Retry once on the client after the `Retry-After` value.

### 27. Whole files are held in memory on the server and in the browser
`sharing/router.py:853-869`, `transfers/router.py:298-314`, `share/page.tsx:346`. Every
download is read, decrypted and sent from memory, then turned into a `Blob` in the
browser. This is fine at the 100 MB limit for desktop browsers, but it can crash a
low-memory phone tab partway through (which hits #2). This is a known MVP limit
(`MAX_FILE_BYTES` comment); worth listing for testers.

### 28. `test_keystore_entries_expire` depends on a 200 ms margin
`backend/tests/unit/test_keystore.py:23-30`. The test writes with `ex=1`, sleeps 1.2 s, and
expects the key to be gone. On a busy CI runner, or with fakeredis using wall-clock time,
this can flake. Use `px=` with a shorter TTL and poll up to a deadline, or freeze time.

### 29. Headers worth checking if the bot check fails for more testers
`frontend/nginx/security_headers.conf:7, 19-21`. The tester's failure looked like a
problem on their device (the widget loaded; Cloudflare rejected the device). If more
testers start failing, `Referrer-Policy: no-referrer` and
`Cross-Origin-Embedder-Policy: credentialless` are the first things to test. Both change
what Cloudflare's iframe can see. Get the 6-digit error code from "Troubleshoot" first.

## Found in the second pass

### 30. Changing the password to the current one uses up the authenticator code
`backend/app/modules/account/router.py:118-122`. `_check_code` saves the TOTP step
*before* the check that the new password differs. A user who types the same password gets
*"Choose a password different from the current one"*. When they retry with the same code,
it fails with *"Code already used, wait for the next one"*. Do the cheap checks first.

### 31. Password and code checks on account pages have no attempt limit
`backend/app/modules/account/router.py:49-67`. Password change, deactivation and deletion
re-check the password (and the code), but failures aren't counted anywhere. Someone who
has a signed-in session (for example, a shared computer left signed in) can guess the
password, or the 6-digit code, with no limit. These checks should count toward the same
MFA failure budget and lockout that sign-in uses.

### 32. Admin: bad `user_id` values
`backend/app/modules/admin/router.py:202-300`. `user_id` is typed `str`. A value that isn't
a UUID reaches Postgres and comes back as a 500. The "you can't demote or suspend yourself"
check compares raw strings, so the admin's own id in upper case gets past it. Type it as
`UUID`.

### 33. Admin: raw exception text in the response
`backend/app/modules/admin/router.py:243-250`. `detail=f"{error_prefix}: {exc}"` sends the
Redis error text (hosts, ports) to the browser. Log it on the server and return a fixed
message.

### 34. Deleting a folder during an upload into it gives a 500
`backend/app/modules/folders/router.py:163-194`. The files in the subtree are deleted, then
the folder. `transfer_packages.folder_id` is `ON DELETE RESTRICT`, so a file created in
between makes the second `DELETE` fail with an IntegrityError (500). Return a 409 ("Files
were added while deleting, try again") instead.

### 35. Unsaved trace results are lost on a deploy
`backend/app/modules/forensics/router.py:273-283`. Results waiting to be saved are kept in
a dict in the API process for an hour. A restart or deploy, which happens on every merge to
staging, loses them, and "Save report" then says *"This trace has expired"*. Store them in
Redis with the same TTL. (Fixed in PR J: encrypted with KEYSTORE_KEK, bound to owner and
report id, erased on account deletion.)

### 36. Withdrawn
Abandoned trace uploads are removed after 10 minutes by
`maintenance.run_cleanup` (`cleanup_stale_forensics_staging`). Not a bug.

### 37. Migrations are kept in two folders
`backend/app/migrations_sql/` and `database/migrations/` hold the same files. `006` already
differs (by a trailing blank line). The dev compose file loads one and the API the other,
so a future change made to only one copy will apply differently in dev and staging. Keep
one folder and point the other users at it.

---

## PR plan

Each PR is opened from `claude/new-session-nofu1n`, merged into `main` with a merge commit
(`scripts/resolve_release.sh` relies on first-parent history), and the branch is then
restarted from `main` for the next one.

| PR | Title | Fixes | Status |
|----|-------|-------|--------|
| A | Recipient share page: keep the link across reloads, friendlier code entry | #1, #10, #12, #13, #15 (link part), #11, #21 (show the wait) | Done |
| B | Share downloads: free retries within a verified session, fair release, keep older code | #2, #3, #7, #9 | Done |
| C | Sign-in, sign-up and reset flow fixes | #4, #18, #19, #24, #25, #26, #30 | Done |
| D | Clear error messages, and the Turnstile failure path | #5, #14, #15 (upload part) | Done |
| E | Uploads: don't fail running uploads, quieter polling, session kept alive | #6, #17 | Done |
| F | Sender share panel: expiry, default mode, copy link | #8, #22, #23 | Done |
| G | In-page dialogs instead of `prompt` and `confirm` | #16 | Done |
| H | Backend hardening: rename, account re-auth limits, admin ids, folder delete, test flake | #20, #28, #31, #32, #33, #34 | Done |
| I | Keep the migrations in one folder (`backend/app/migrations_sql`) | #37 | Done |
| J | Unsaved trace results kept in Redis (encrypted), so a deploy doesn't lose them | #35 | Done |

**Not changed:** #27 (memory use: a known MVP limit that needs streaming downloads),
#29 (needs the tester's error code first), #36 (withdrawn).

---

## Not covered

The second pass covered the account, admin, folders, forensics router, email verification,
migrations, and the worker's retry and acknowledgement handling. I still haven't reviewed
the watermark algorithm or the trace jobs in depth. None of the items
above has been reproduced in a browser yet. #1, #3, #4 and #12 are the quickest to confirm
on a real phone.
