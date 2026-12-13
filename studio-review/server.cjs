// No package imports, directory listing, access log, uploads or HTML rewriting.
'use strict'
const http = require('node:http')
const fs = require('node:fs')
const crypto = require('node:crypto')
const { pipeline } = require('node:stream')
const { readFile, open } = fs.promises
const [data, host, owner] = process.argv.slice(2)
const digest = value => crypto.createHash('sha256').update(value).digest('hex')
const lock = "default-src 'none'; base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'"
const base = {
  'Content-Security-Policy': lock, 'Cache-Control': 'private, no-store',
  'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer', 'X-Robots-Tag': 'noindex, nofollow, noarchive',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'Cross-Origin-Opener-Policy': 'same-origin',
  'X-DNS-Prefetch-Control': 'off',
}

function policy(id, file, origin) {
  // Top-level audio/video opens in the browser's own player, which reloads
  // the same URL using a range request under this response's policy.
  if (/^(audio|video)\//.test(file.type)) return lock + "; media-src 'self'"
  if (file.type.startsWith('image/')) return lock + "; img-src 'self' data:"
  if (!file.type.startsWith('text/html')) return lock
  // An opaque origin isolates each review from storage and other reviews.
  const assets = origin + id + '/'
  const scripts = file.scripts.map(hash => "'sha256-" + hash + "'").join(' ')
  return [lock, 'sandbox allow-scripts allow-downloads',
    "script-src " + assets + " 'unsafe-hashes' " + scripts,
    "style-src 'unsafe-inline' " + assets, 'img-src data: blob: ' + assets,
    'media-src data: blob: ' + assets, 'font-src data: ' + assets].join('; ')
}

function reject(res, status = 404) {
  res.writeHead(status, { ...base, 'Content-Length': '0', 'Connection': 'close' })
  res.end()
}

const webHost = host.replace(/:8446$/, ':10000')
const cookieName = '__Secure-studioReview'
const lifetime = 90 * 24 * 3600
const now = () => Math.floor(Date.now() / 1000)
const mac = (verifier, value, scope = 'browser-v1') => crypto.createHmac('sha256', verifier).update(scope + ':' + value).digest('hex')
const equal = (a, b) => a.length === b.length && crypto.timingSafeEqual(Buffer.from(a), Buffer.from(b))

function remembered(h, verifier, name = cookieName, scope) {
  const pair = (h.cookie || '').split(/;\s*/).find(c => c.startsWith(name + '='))
  const value = pair?.slice(name.length + 1)
  const match = /^(\d{10}\.(?:(\d{10})\.)?[a-f0-9]{32})\.([a-f0-9]{64})$/.exec(value || '')
  if (!match || !equal(match[3], mac(verifier, match[1], scope))) return 0
  // Upgrade tickets also carry their own signed, one-minute deadline.
  if (scope ? !(Number(match[2]) > now()) : match[2]) return 0
  const expires = Number(match[1].slice(0, 10))
  return expires > now() ? expires : 0
}

function promptCode(res, failed = false) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Unlock Studio</title>
<link rel="icon" href="data:,"><style>
:root{color-scheme:light dark;--bg:#f5f7f4;--ink:#173832;--sub:#516861;--line:#9aacaa;--btn:#12654f;--btntext:#fff;--field:white;--alert:#ab3427}
@media(prefers-color-scheme:dark){:root{--bg:#101e1c;--ink:#ecf6ef;--sub:#b5cbc4;--line:#526e67;--btn:#86dfbb;--btntext:#122b25;--field:#192e28;--alert:#ffb2a8}}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--bg);font:17px/1.48 -apple-system,BlinkMacSystemFont,sans-serif}
main{width:min(100% - 44px,390px);margin:clamp(36px,14vh,150px) auto}
header{display:flex;gap:9px;align-items:center;font-size:16px;font-weight:600}
h1{font-size:clamp(30px,8vw,38px);letter-spacing:-.05em;line-height:1.1;margin:34px 0 12px}
p{margin:0 0 24px;color:var(--sub)}label{font-size:15px;font-weight:600}
input,button{display:block;width:100%;border-radius:12px;padding:14px 16px;font:inherit}
input{background:var(--field);border:1px solid var(--line);margin:6px 0 14px;letter-spacing:.06em}
button{font-weight:600;color:var(--btntext);background:var(--btn);border:0;cursor:pointer}small{display:block;color:var(--sub);margin:16px 0;font-size:14px}
[role=alert]{color:var(--alert);margin:0 0 14px;font-size:15px}
</style></head><body><main><header><svg width="20" height="22" viewBox="0 0 20 22" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="2" y="9" width="16" height="12" rx="3"/><path d="M5 9V6a5 5 0 0 1 10 0V9M10 14v2"/></svg>Studio</header>
<h1>Unlock Studio</h1><p>Enter the private code from your chat. This browser will remember you across Studio apps and reviews for up to 90 days.</p>
<form method="post"><label for="code">Private code</label><input type="password" name="code" id="code" autocomplete="current-password" autocapitalize="off" spellcheck="false" required maxlength="64">
${failed ? '<p role="alert">That code didn’t match. Check it and try again.</p>' : ''}
<button>Continue</button></form><small>Use a browser you trust. No app or VPN required.</small></main></body></html>`
  const csp = lock.replace("form-action 'none'", "form-action 'self'") + "; style-src 'unsafe-inline'; img-src data:"
  res.writeHead(401, { ...base, 'Content-Security-Policy': csp, 'Content-Type': 'text/html; charset=utf-8' })
  res.end(html)
}

const failures = new Map()
let remaining = 600
setInterval(() => { remaining = 600 }, 10000).unref()
setInterval(() => failures.clear(), 60000).unref()

async function login(req, res, config, location, app) {
  const h = req.headers
  // no-referrer causes browser form POSTs to carry Origin: null. Only
  // accept that case with the browser's same-origin Fetch Metadata signal.
  const sameOrigin = h.origin === 'https://' + webHost ||
    (h.origin === 'null' && h['sec-fetch-site'] === 'same-origin')
  if (!sameOrigin || h['content-type'] !== 'application/x-www-form-urlencoded' ||
      h['transfer-encoding'] || !h['content-length'] || Number(h['content-length']) > 256)
    return reject(res, 403)
  const client = (h['x-forwarded-for'] || 'local').split(',').pop().trim().slice(0, 64)
  if ((failures.get(client) || 0) >= 8) return reject(res, 429)
  let body = ''
  for await (const chunk of req) {
    body += chunk
    if (body.length > 256) return reject(res, 413)
  }
  const code = new URLSearchParams(body).get('code')?.replace(/[\s-]/g, '').toUpperCase() || ''
  if (!equal(digest(code), config.verifier)) {
    failures.set(client, (failures.get(client) || 0) + 1)
    return promptCode(res, true)
  }
  const expires = now() + lifetime
  const cookie = browserCookie(config, expires)
  if (app) return openApp(res, config, app, expires, cookie)
  res.writeHead(303, { ...base, 'Set-Cookie': cookie, 'Location': location, 'Content-Length': '0' })
  res.end()
}

function browserCookie(config, expires) {
  const value = expires + '.' + crypto.randomBytes(16).toString('hex')
  return cookieName + '=' + value + '.' + mac(config.verifier, value) +
    '; Path=' + config.prefix + '; Max-Age=' + (expires - now()) + '; Secure; HttpOnly; SameSite=None'
}

// The relay also hosts unrelated services. Never issue a host-wide cookie or
// accept a caller-supplied redirect. Keep the original signed expiration.
function openApp(res, config, app, expires, ...cookies) {
  const seconds = expires - now()
  if (seconds <= 0) return promptCode(res)
  const value = expires + '.' + crypto.randomBytes(16).toString('hex')
  const tag = crypto.createHmac('sha256', config.verifier).update('app-v1:' + app.id + ':' + value).digest('hex')
  const ticket = '__Secure-studioApp=' + value + '.' + tag + '; Path=' + app.path +
    '; Max-Age=' + seconds + '; Secure; HttpOnly; SameSite=Lax'
  res.writeHead(303, { ...base, 'Set-Cookie': [...cookies, ticket],
    'Location': app.path + '?studio=1', 'Content-Length': '0' })
  res.end()
}

async function settings() {
  const config = JSON.parse(await readFile(data + '/.browser.json', 'utf8'))
  if (!/^\/reviews-[a-f0-9]{48}\/$/.test(config.prefix) || !/^[a-f0-9]{64}$/.test(config.verifier))
    throw Error('Invalid Studio configuration')
  return config
}

async function serve(req, res) {
  if (--remaining < 0) return reject(res, 429)
  const h = req.headers
  const web = h.host === webHost
  if (!web && (h.host !== host || !h['tailscale-user-login'] ||
      digest(h['tailscale-user-login']) !== owner)) return reject(res)
  const submit = web && req.method === 'POST'
  if (!submit && (!['GET', 'HEAD'].includes(req.method) || h['transfer-encoding'] ||
      (h['content-length'] && h['content-length'] !== '0'))) return reject(res, 405)
  const target = web && /^\/session\/([a-f0-9]{64})$/.exec(req.url)
  if (target) {
    const paths = JSON.parse(await readFile(data + '/.apps.json', 'utf8'))
    const path = paths.find(p => typeof p === 'string' && /^\/[a-z][a-z0-9-]{0,31}-[a-f0-9]{48}\/$/.test(p)
      && !p.startsWith('/reviews-') && digest(p) === target[1])
    if (!path) return reject(res)
    const config = await settings()
    const app = { path, id: target[1] }
    if (submit) return login(req, res, config, null, app)
    const expires = remembered(h, config.verifier)
    const upgrade = remembered(h, config.verifier, '__Secure-studioUpgrade', 'upgrade-v1:' + app.id)
    if (upgrade) {
      const clear = '__Secure-studioUpgrade=; Path=' + config.prefix + 'session/' + app.id +
        '; Max-Age=0; Secure; HttpOnly; SameSite=Lax'
      if (upgrade > expires) return openApp(res, config, app, upgrade, browserCookie(config, upgrade), clear)
      return openApp(res, config, app, expires, clear)
    }
    return expires ? openApp(res, config, app, expires) : promptCode(res)
  }
  const match = /^\/([a-f0-9]{48})\/([^?#]+)(?:\?[^#]*)?$/.exec(req.url)
  if (!match || req.url.length > 4096) return reject(res)
  const [, id, path] = match
  const dir = data + (web ? '/browser/' : '/') + id
  const manifest = JSON.parse(await readFile(dir + '/manifest.json', 'utf8'))
  // User-supplied filenames are lookup keys only. Only the generated id and
  // content digest go into filesystem paths. No fallback to the source tree.
  const name = decodeURIComponent(path)
  if (!Object.hasOwn(manifest, name)) return reject(res)
  let origin = 'https://' + host + '/'
  if (web) {
    const config = await settings()
    if (submit) return login(req, res, config, config.prefix + id + '/' + path)
    if (!remembered(h, config.verifier)) return promptCode(res)
    origin = 'https://' + webHost + config.prefix
  }
  const file = manifest[name]
  if (!/^[a-f0-9]{64}$/.test(file.sha)) return reject(res)
  const fd = await open(dir + '/' + file.sha, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW)
  let streaming = false
  try {
    const { size } = await fd.stat()
    const headers = { ...base, 'Content-Type': file.type, 'Content-Security-Policy': policy(id, file, origin),
      'Content-Disposition': (file.download ? 'attachment' : 'inline') +
        "; filename*=UTF-8''" + encodeURIComponent(name.split('/').pop()).replace(/['()*]/g, c => '%' + c.charCodeAt(0).toString(16)),
      'Accept-Ranges': 'bytes', 'Content-Length': size }
    let start = 0, end = size - 1
    if (h.range && req.method === 'GET') {
      const parts = /^bytes=(\d*)-(\d*)$/.exec(h.range)
      if (!parts || !(parts[1] || parts[2])) return reject(res, 416)
      start = parts[1] ? Number(parts[1]) : Math.max(0, size - Number(parts[2]))
      if (parts[1] && parts[2]) end = Math.min(end, Number(parts[2]))
      if (start > end) return reject(res, 416)
      headers['Content-Range'] = 'bytes ' + start + '-' + end + '/' + size
      headers['Content-Length'] = end - start + 1
    }
    // Sandboxed HTML has an opaque origin. Only allow actual font loads,
    // never JavaScript fetches or document data, to cross that boundary.
    if (file.type.startsWith('font/') && h.origin === 'null' && h['sec-fetch-dest'] === 'font')
      headers['Access-Control-Allow-Origin'] = 'null'
    res.writeHead(headers['Content-Range'] ? 206 : 200, headers)
    if (req.method === 'HEAD' || !size) return res.end()
    pipeline(fd.createReadStream({ start, end }), res, () => {})
    streaming = true
  } finally {
    if (!streaming) await fd.close()
  }
}

if (!data || !host || !/^[a-f0-9]{64}$/.test(owner)) throw Error('Missing review configuration')
// Fail closed on accidental launch outside the installed sandbox.
try { fs.readdirSync('/Users'); throw Error('Sandbox required') }
catch (e) { if (e.code !== 'EPERM' && e.code !== 'EACCES') throw e }
const server = http.createServer({
  maxHeaderSize: 16384, headersTimeout: 5000, requestTimeout: 10000,
  keepAliveTimeout: 3000, connectionsCheckingInterval: 1000,
}, (req, res) => serve(req, res).catch(() => res.headersSent ? res.destroy() : reject(res)))
server.maxConnections = 64
server.setTimeout(30000, socket => socket.destroy())
server.on('checkContinue', (req, res) => reject(res, 417))
server.on('clientError', (_, socket) => socket.destroy())
server.listen(17847, '127.0.0.1')
