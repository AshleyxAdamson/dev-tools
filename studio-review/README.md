# Private Studio reviews

Ashley usually reads reviews away from the Studio. Send a labeled link in chat after checking the result at phone width. The viewing device needs Tailscale connected as the same user as the Studio. The Studio must be awake with its user session running. There is no public fallback.

## Publish

Run from any project. Use the full path of the final output. Each invocation creates a new, independent snapshot.

```sh
~/dev-tools/bin/studio-review "/path/to/report.pdf"
~/dev-tools/bin/studio-review "/path/to/index.html" "/path/to/images/cover.png" "/path/to/chart.js"
~/dev-tools/bin/studio-review --revoke "https://HOST:8446/ID/report.pdf"
```

- The first file is the entry. Name only required assets under the entry's folder, using direct paths without `..`. Hidden names, symlinks in the bundle, hard-linked files and whole directories are rejected. No automatic crawling. Review content, including metadata and archives, for secrets and unintended data before publishing.
- Inline formats include HTML, PDF, text, Markdown as text, common images, audio and video. Office documents, CSV/TSV, ZIP, single-file Pages/Numbers, EPUB and RTF download. Give a phone-readable PDF or HTML preview alongside editable files. See `review.py` for exact extensions.
- Use responsive, UTF-8 HTML with relative asset paths. Bundle scripts into classic JS or use inline scripts. Use embedded fonts for maximum compatibility. The opaque browser sandbox supports local controls. Remote resources, fetch, storage, forms, workers and embedded frames are restricted. Only publish trusted output. The sandbox cannot prevent every navigation or make third-party content safe. Use an approved secured app for live feedback, editable state or server logic.
- The tool verifies the dedicated route, root denial and the bytes and MIME of every named file over verified HTTPS. A failed check removes the new copy. Check that the actual page renders, plays or downloads, with no missing dependencies. Test controls in a real browser, including at phone width. Some embedded browsers block private hosts. Try Safari or a standalone browser with Tailscale connected.
- Copies stay in `~/factory/data/studio-review` until revoked, independent of source changes. Each unlisted URL contains a random 192-bit identifier. Keep links in private chat, out of repositories, tickets and access logs. Revoke removes the entire snapshot, including its assets, and checks for 404. It leaves source files and other snapshots alone. To rotate a link, publish and verify a fresh copy and revoke the old one. Downloads already saved elsewhere remain.

## Security and operation

[Tailscale Serve identity headers](https://tailscale.com/docs/features/tailscale-serve#identity-headers) authenticate the owner through a dedicated private HTTPS origin on port 8446. The server checks the exact host and a pinned hash of the Studio owner's login, then requires the random path. It serves only manifest entries by content digest. No index, upload, data writes or general proxy. Keep the host trusted. Other local processes can reach loopback and forge a header, so never disclose review identifiers to them. The private data directory is mode 700. The sandbox limits what the server process can read, prevents writes to the store, and blocks outbound networking, process creation and other listeners. The code binds only to 127.0.0.1 on port 17847. Do not add a LAN listener or a Funnel route.

The installed LaunchAgent reads the versioned server and Seatbelt profile at startup, using the pinned Node executable, a clean environment and a private error log at `~/factory/logs/studio-review.log`. It restarts after a crash or login. There is no dependency on a chat, terminal session or project checkout under Documents. Test from the Studio after changing the service or runtime.

```sh
cd "$HOME/dev-tools"
python3 -B studio-review/test_review.py
python3 -B studio-review/install.py
python3 -B studio-review/install.py --apply
STUDIO_LIVE=1 python3 -B studio-review/test_review.py
```

The installer checks for conflicting routes or jobs, probes the sandbox, and starts or restarts only this job. It creates the private Serve mapping if absent. It refuses changes to the pinned identity, runtime or launch arguments. Inspect any mismatch against the existing plist before replacing anything. The live test publishes a synthetic page, checks authorization, ranges, methods, traversal and isolation, then revokes it. An explicit sandbox denial is required for every negative probe. If the sandbox fails, fix the profile or runtime before proceeding.

To take the service offline, first confirm that the dedicated private port still belongs only to this service. Never reset Serve or change another route. Disable only this mapping with `tailscale serve --https=8446 off`. The local process remains sandboxed and the saved copies stay intact. Re-run the installer and live test to restore access.
