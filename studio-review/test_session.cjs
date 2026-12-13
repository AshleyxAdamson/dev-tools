const test = require('node:test')
const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const session = require('./app-session.cjs')
const id = 'a'.repeat(64)
const config = { prefix: '/reviews-' + 'b'.repeat(48) + '/', verifier: 'd'.repeat(64) }
const legacy = {name:'__Secure-ytsCourse', scope:'course-v1'}
const now = Math.floor(Date.now()/1000)
function issue(scope, seconds = 60) {
  const value = (now + seconds) + '.' + 'a'.repeat(32)
  return value + '.' + crypto.createHmac('sha256',config.verifier).update(scope+':'+value).digest('hex')
}
function check(cookie, url='/', settings=config) {
  const res = {writeHead(status,h){this.status=status; this.headers=h},end(){},setHeader(k,v){this[k]=v}}
  res.allowed = session({headers:{cookie}, method:'GET', url},res,{},settings,id,legacy)
  return res
}
test('only the entry can redirect, with a loop guard',()=>{
  assert.equal(check('').headers.Location,config.prefix+'session/'+id)
  assert.equal(check('', '/answers').status,401)
  assert.equal(check('', '/?studio=1').status,401)
  assert.equal(check('', '/', {...config,prefix:'//outside/'}).status,503)
})
test('reject other apps, expired sessions, rotation and malformed cookies',()=>{
  const cookie = '__Secure-studioApp=' + issue('app-v1:'+id)
  assert.ok(check(cookie,'/answers').allowed)
  for(const bad of [cookie+'x', '__Secure-studioApp='+issue('app-v1:'+id,-1),
    '__Secure-studioApp='+issue('app-v1:'+'c'.repeat(64)), '__Secure-studioApp='+issue('browser-v1')])
    assert.equal(check(bad,'/answers').status,401)
  assert.equal(check(cookie,'/answers',{...config,verifier:'e'.repeat(64)}).status,401)
})
test('legacy login upgrades on a visit with unchanged expiry',()=>{
  const cookies=check(legacy.name+'='+issue(legacy.scope))['Set-Cookie']
  assert.ok(cookies[0].includes('Path='+config.prefix+';'))
  assert.ok(cookies[0].startsWith('__Secure-studioReview='+(now+60)+'.'))
  assert.ok(check(cookies[1].split(';')[0],'/answers').allowed)
  assert.ok(cookies[2].includes('Max-Age=0'))
})
