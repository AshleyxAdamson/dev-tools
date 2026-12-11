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

function policy(id, file) {
  // Top-level audio/video opens in the browser's own player, which reloads
  // the same URL using a range request under this response's policy.
  if (/^(audio|video)\//.test(file.type)) return lock + "; media-src 'self'"
  if (file.type.startsWith('image/')) return lock + "; img-src 'self' data:"
  if (!file.type.startsWith('text/html')) return lock
  // An opaque origin isolates each review from storage and other reviews.
  const assets = 'https://' + host + '/' + id + '/'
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

// One Studio account. Bound total work and unauthenticated request volume.
let remaining = 600
setInterval(() => { remaining = 600 }, 10000).unref()
async function serve(req, res) {
  if (--remaining < 0) return reject(res, 429)
  const h = req.headers
  if (h.host !== host || !h['tailscale-user-login'] ||
      digest(h['tailscale-user-login']) !== owner) return reject(res)
  if (!['GET', 'HEAD'].includes(req.method) || h['transfer-encoding'] ||
      (h['content-length'] && h['content-length'] !== '0')) return reject(res, 405)
  const match = /^\/([a-f0-9]{48})\/([^?#]+)(?:\?[^#]*)?$/.exec(req.url)
  if (!match || req.url.length > 4096) return reject(res)
  const [, id, path] = match
  const manifest = JSON.parse(await readFile(data + '/' + id + '/manifest.json', 'utf8'))
  // User-supplied filenames are lookup keys only. Only the generated id and
  // content digest go into filesystem paths. No fallback to the source tree.
  const name = decodeURIComponent(path)
  if (!Object.hasOwn(manifest, name)) return reject(res)
  const file = manifest[name]
  if (!/^[a-f0-9]{64}$/.test(file.sha)) return reject(res)
  const fd = await open(data + '/' + id + '/' + file.sha, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW)
  let streaming = false
  try {
    const { size } = await fd.stat()
    const headers = { ...base, 'Content-Type': file.type, 'Content-Security-Policy': policy(id, file),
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
