// Passed as source to node -e. No probe files are deployed to the data store.
const fs = require('node:fs')
const net = require('node:net')
const cp = require('node:child_process')
const [home, data, server, temp] = process.argv.slice(1)
const rejected = new Set(['EPERM', 'EACCES'])
let count = 0
function blocked(name, err) {
  if (!rejected.has(err?.code)) throw Error(name + ': ' + (err?.code || 'ALLOWED'))
  count++
}
function deny(name, fn) {
  let error
  try { fn() } catch (e) { error = e }
  blocked(name, error)
}
fs.readFileSync(server)
fs.readdirSync(data)
for (const path of [home, '/System/Volumes/Data' + home, home + '/.ssh', home + '/factory',
    temp, '/private/tmp', '/Volumes', '/opt/homebrew/etc', '/private/etc/hosts',
    '/private/var/log', '/Library', '/Applications']) {
  deny('read ' + path, () => path === '/private/etc/hosts' ? fs.readFileSync(path) : fs.readdirSync(path))
}
for (const path of [data, home, '/private/tmp', require('node:path').dirname(server)]) {
  deny('write ' + path, () => fs.writeFileSync(path + '/.review-probe-' + process.pid, 'probe', {flag: 'wx'}))
}
for (const cmd of ['/bin/sh', '/opt/homebrew/bin/tailscale', process.execPath]) {
  deny('execute ' + cmd, () => cp.execFileSync(cmd, ['--version']))
}
deny('signal parent', () => process.kill(process.ppid, 0))
function network(opts, bind = false) {
  return new Promise((resolve, reject) => {
    const s = bind ? net.createServer() : new net.Socket()
    s.once('error', err => {
      try { blocked(JSON.stringify(opts), err); resolve() } catch (e) { reject(e) }
    })
    s[bind ? 'listen' : 'connect'](opts, () => reject(Error('ALLOWED ' + JSON.stringify(opts))))
  })
}
Promise.all([
  network({path: '/var/run/tailscaled.socket'}),
  ...['127.0.0.1', '192.168.1.1', '192.0.2.1'].map(host => network({host, port: 11434})),
  ...['127.0.0.1', '0.0.0.0'].map(host => network({host, port: 0}, true)),
]).then(() => console.log('Sandbox verified:', count, 'denials, app and review data readable'))
