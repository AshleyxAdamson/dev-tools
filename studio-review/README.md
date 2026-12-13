# Private Studio reviews

Ashley usually reads reviews away from the Studio. Send a labeled link in chat after checking the result at phone width. The viewer uses an ordinary browser with no Tailscale client, VPN or app. A private code unlocks a trusted browser for up to 90 days. The Studio must be awake with its user session running.

## Publish

Run from any project. Use the full path of the final output. Each invocation creates a new, independent snapshot.

```sh
~/dev-tools/bin/studio-review "/path/to/report.pdf"
~/dev-tools/bin/studio-review "/path/to/index.html" "/path/to/images/cover.png" "/path/to/chart.js"
~/dev-tools/bin/studio-review --revoke "https://HOST:10000/reviews-PREFIX/ID/report.pdf"
```

- The first file is the entry. Name only required assets under the entry's folder, using direct paths without `..`. Hidden names, symlinks in the bundle, hard-linked files and whole directories are rejected. No automatic crawling. Review content, including metadata and archives, for secrets and unintended data before publishing.
- Inline formats include HTML, PDF, text, Markdown as text, common images, audio and video. Office documents, CSV/TSV, ZIP, single-file Pages/Numbers, EPUB and RTF download. Give a phone-readable PDF or HTML preview alongside editable files. See `review.py` for exact extensions.
- Use responsive, UTF-8 HTML with relative asset paths. Bundle scripts into classic JS or use inline scripts. Use embedded fonts for maximum compatibility. The opaque browser sandbox supports local controls. Remote resources, fetch, storage, forms, workers and embedded frames are restricted. Only publish trusted output. The sandbox cannot prevent every navigation or make third-party content safe. Use an approved secured app for live feedback, editable state or server logic.
- The tool uses public DNS and verified TLS to check the external route, prompt, code sign-in, and bytes and MIME of every named file. It rejects private DNS answers. A failed check removes the new copy. Check that the actual page renders, plays or downloads, with no missing dependencies. Test controls in a real browser, including at phone width. Some embedded browsers block private hosts. Try Safari or another standalone browser. In browser tests, capture the output of `~/dev-tools/bin/studio-review --code` directly into memory and fill the password field without printing it. Disable traces, screenshots of secrets, browser-state files and network logging.
- Copies stay in `~/factory/data/studio-review` until revoked, independent of source changes. Each unlisted URL contains a random 192-bit identifier. Keep links in private chat, out of repositories, tickets and access logs. Revoke removes the entire snapshot, including its assets, and checks for 404. It leaves source files and other snapshots alone. To rotate a link, publish and verify a fresh copy and revoke the old one. Downloads already saved elsewhere remain.

## Security and operation

Only the Studio runs Tailscale. Its [HTTPS relay](https://tailscale.com/docs/features/tailscale-funnel) already serves other apps on port 10000. The installer only adds the random review prefix to that existing relay. It refuses a public root handler, a conflict or a private port. The rest of the port is shared, so the code, prefix, per-review path and session cookies must stay private. Never serve untrusted HTML or JavaScript on this origin. The old account-only service on port 8446 keeps its original identity check and a separate snapshot namespace. Old snapshots never appear on the browser route. Republish the requested output for browser access.

A new browser needs the code and a valid review link. A successful form submission sets a signed, path-scoped Secure, HttpOnly cookie for 90 days. The browser can discard it early, especially in private mode. SameSite=None allows the sandboxed preview to load its own authenticated assets. The cookie can only be used with a valid, unlisted review URL. There is no file index. The code is shared across Ashley’s reviews. Do not give it to other people or include it with routine review links.

- The private access record is `~/factory/studio-review-access.json` (mode 600, outside the sandbox). Use `~/dev-tools/bin/studio-review --code` only to give Ashley the code privately on setup or request, or in memory for verification. Keep it out of logs, URLs, artifacts, change history and recordings.
- To invalidate every remembered browser and replace the code, use `~/dev-tools/bin/studio-review --rotate-code` only when authorized. It prints the new code. Send it privately to Ashley. Verify the old session fails and the new code works. Revoke individual snapshots instead when only one document should go offline.
- Rotation removes the previous verifier before writing the new code. If a write fails after that point, browser access stays offline. Fix the write failure and retry the authorized rotation. The installer and `--code` refuse mismatched records so they cannot silently restore a retired code or report an unusable one.
- The server reads a verifier, serves only manifest entries by digest and has no uploads, general proxy or data writes. The private data directory is mode 700. Seatbelt limits reads, prevents writes to the store, and blocks outbound networking, process creation and other listeners. The code binds only to 127.0.0.1 on port 17847. Do not add a LAN listener or another relay.

### Shared browser sign-in

Use the same Studio login for every trusted owner app on the browser relay. A browser that has already opened a review can enter an app without typing the code again. Signing in from an app also unlocks reviews. Each app gets a separate signed cookie scoped to its own path and limited to the remaining Studio session. The relay hosts unrelated services. Never use a root cookie, pass a credential in a URL or add a caller-controlled return destination.

- Register only verified owner apps. Keep a mode-600 JSON array of their exact private relay paths in `~/factory/data/studio-review/.apps.json`. Each path has a lowercase name, a dash, 48 random hex characters and a trailing slash. Verify its backend and the absence of nested routes before adding it. Remove it before retiring or reassigning a path. Removing an entry stops new sign-ins. Take the route offline to end access immediately.
- Bundle `app-session.cjs` with the trusted server. Pin its app ID to the SHA-256 hex digest of the exact path. Check Host and allowlisted routes first. Read the current Studio verifier on every request and call `studioSession(req, res, baseHeaders, config, id)` before any protected output or write. Return immediately on false. Only the app root and its fixed return query initiate navigation. APIs fail with 401. Limit verifier access to trusted, sandboxed owner services because it can sign sessions.
- The Yours to Say listening test uses the adapter in `~/factory/data/yts-course`. Rebuild there with `python3 -B prepare.py` and restart its LaunchAgent after updating the helper. Its old path-specific cookie remains valid for open forms and upgrades on the next visit. Sign-in does not touch saved responses.
- Check both entry orders in fresh browser profiles and confirm that code rotation invalidates both session types. Run `node --test studio-review/test_session.cjs` alongside the checks below.

The installed LaunchAgent reads the versioned server and Seatbelt profile at startup, using the pinned Node executable, a clean environment and a private error log at `~/factory/logs/studio-review.log`. It restarts after a crash or login. There is no dependency on a chat, terminal session or project checkout under Documents. Test from the Studio after changing the service or runtime.

```sh
cd "$HOME/dev-tools"
python3 -B studio-review/test_review.py
python3 -B studio-review/install.py
python3 -B studio-review/install.py --apply
STUDIO_LIVE=1 python3 -B studio-review/test_review.py
```

The installer checks for conflicting routes or jobs, probes the sandbox, and starts or restarts only this job. It checks the legacy mapping and creates the scoped browser route if absent. It refuses changes to the pinned identity, runtime or launch arguments. Inspect any mismatch against the existing plist before replacing anything. The live test publishes a synthetic page, checks the code challenge, sign-in, bad cookies, ranges, methods, traversal and isolation, then revokes it. An explicit sandbox denial is required for every negative probe. If the sandbox fails, fix the profile or runtime before proceeding.

To take browser access offline, confirm the exact prefix from the private access record matches this service, then remove only that path with `tailscale funnel --https=10000 --set-path="$prefix" off`. Never reset Serve, remove the entire port, or touch another route. Existing local copies and the separate private route stay intact. Re-run the installer and live test to restore access.
