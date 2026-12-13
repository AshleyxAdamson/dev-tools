// Bundle inside a trusted Studio app. No listeners, network calls or code entry.
// The caller checks Host, route, body limits and method before invoking this.
function studioSession(req, res, headers, config, id, legacy = null) {
  const crypto = require('node:crypto')
  const { prefix, verifier } = config
  const now = Math.floor(Date.now() / 1000)
  const finish = (status, extra = {}) => {
    res.writeHead(status, { ...headers, ...extra, 'Content-Length': '0' })
    res.end()
    return false
  }
  if (!/^\/reviews-[a-f0-9]{48}\/$/.test(prefix) ||
      !/^[a-f0-9]{64}$/.test(verifier) || !/^[a-f0-9]{64}$/.test(id)) return finish(503)
  const sign = (scope, value) => crypto.createHmac('sha256', verifier).update(scope + ':' + value).digest('hex')
  function expiry(name, scope) {
    const pair = (req.headers.cookie || '').split(/;\s*/).find(c => c.startsWith(name + '='))
    const match = /^(\d{10}\.[a-f0-9]{32})\.([a-f0-9]{64})$/.exec(pair?.slice(name.length + 1) || '')
    if (!match || !crypto.timingSafeEqual(Buffer.from(match[2]), Buffer.from(sign(scope, match[1])))) return 0
    return Number(match[1].slice(0, 10))
  }
  const scope = 'app-v1:' + id
  if (expiry('__Secure-studioApp', scope) > now) {
    if (req.url === '/?studio=1') return finish(303, { Location: './' })
    return true
  }
  const entry = req.method === 'GET' && (req.url === '/' || req.url === '/?studio=1')
  // One-time upgrade for pre-existing app logins, never extending their lifetime.
  const until = legacy && expiry(legacy.name, legacy.scope)
  if (until > now) {
    if (!entry) return true
    // Only the broker knows the public app path and sees the current review
    // cookie. Let it preserve a later sign-in and scope both cookies explicitly.
    const target = prefix + 'session/' + id
    const value = until + '.' + (now + 60) + '.' + crypto.randomBytes(16).toString('hex')
    const ticket = value + '.' + sign('upgrade-v1:' + id, value)
    return finish(303, { Location: target, 'Set-Cookie': [
      '__Secure-studioUpgrade=' + ticket + '; Path=' + target + '; Max-Age=60; Secure; HttpOnly; SameSite=Lax',
      legacy.name + '=; Max-Age=0; Secure; HttpOnly; SameSite=None',
    ] })
  }
  if (!entry) return finish(401)
  if (req.url === '/?studio=1') {
    res.writeHead(401, { ...headers, 'Content-Type': 'text/plain; charset=utf-8' })
    res.end('Allow cookies for Studio, then reopen the original link.')
    return false
  }
  return finish(303, { Location: prefix + 'session/' + id })
}
module.exports = studioSession
