"""Code-gated reviews on one isolated path of the Studio's existing HTTPS relay."""
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import tempfile
from urllib.parse import urlencode

ACCESS = Path.home() / 'factory/studio-review-access.json'
WEB_PORT = '10000'
COOKIE = '__Secure-studioReview'
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def write_private(dest, record):
    temp = tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, mode='w')
    try:
        with temp:
            json.dump(record, temp)
        os.replace(temp.name, dest)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def load_access():
    info = ACCESS.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Review credentials must be an owner-only file')
    settings = json.loads(ACCESS.read_text())
    if not (re.fullmatch('/reviews-[a-f0-9]{48}/', settings['prefix'])
            and re.fullmatch('[A-Z2-9]{16}', settings['code'])):
        raise ValueError('Invalid browser access settings')
    return settings


def server_record(settings):
    # The server can verify the high-entropy code but cannot read the original.
    verifier = hashlib.sha256(settings['code'].encode()).hexdigest()
    return {'prefix': settings['prefix'], 'verifier': verifier}


def active_access(root):
    settings = load_access()
    path = root / '.browser.json'
    if not path.is_file() or json.loads(path.read_text()) != server_record(settings):
        raise ValueError('Browser access is out of sync. Check the rotation runbook before sharing a code.')
    return settings


def configure(root, rotate=False):
    # An installer must never restore a stale verifier during a rotation.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return configure_locked(root, rotate)
    finally:
        os.close(fd)


def configure_locked(root, rotate):
    path = root / '.browser.json'
    if ACCESS.exists():
        if not rotate:
            return active_access(root)
        settings = load_access()
    elif rotate or path.exists():
        raise ValueError('Missing access record. Recover it before changing the live route.')
    else:
        settings = {'prefix': '/reviews-' + secrets.token_hex(24) + '/'}
    if rotate:
        # No two-file atomic rename. Retire all sessions before committing a
        # new code so a failed second write cannot leave old sessions valid.
        path.unlink(missing_ok=True)
    try:
        settings['code'] = ''.join(secrets.choice(ALPHABET) for _ in range(16))
        write_private(ACCESS, settings)
        write_private(path, server_record(settings))
    except OSError as exc:
        if rotate:
            raise ValueError('Browser access disabled. Resolve the write failure and retry --rotate-code.') from exc
        raise
    return settings


def web_route(state, host, prefix, backend, allow_missing=False):
    # Never turn a private port public. Refuse collisions or a change of origin.
    handlers = state.get('Web', {}).get(host, {}).get('Handlers', {})
    if (state.get('TCP', {}).get(WEB_PORT) != {'HTTPS': True}
            or not state.get('AllowFunnel', {}).get(host) or '/' in handlers):
        raise ValueError('Expected existing HTTPS relay with no root handler')
    related = {p: v for p, v in handlers.items()
               if p.startswith('/reviews-') or v.get('Proxy', '').startswith(backend)}
    if allow_missing and not related:
        return False
    if related != {prefix: {'Proxy': backend}}:
        raise ValueError('Unexpected browser review route. Inspect the scoped mapping.')
    return True


def public_addresses(host):
    # The Studio's own DNS prefers the tailnet. Verify the same TLS endpoint
    # that a phone with no VPN reaches, without sending paths or codes to DNS.
    for resolver in ('1.1.1.1', '8.8.8.8'):
        result = subprocess.run(['/usr/bin/dig', '+short', '+time=2', '+tries=1',
                                 '@' + resolver, host, 'A'], capture_output=True, text=True, timeout=6)
        addresses = []
        for line in result.stdout.splitlines():
            try:
                ip = ipaddress.IPv4Address(line)
            except ValueError:
                continue
            if ip.is_global and not ip.is_multicast:
                addresses.append(str(ip))
        if addresses:
            return addresses
    raise ValueError('Could not verify a public relay address')


class Relay(http.client.HTTPSConnection):
    """Use public DNS for the socket. TLS hostname and certificate checks stay on."""
    def connect(self):
        for ip in self.addresses:
            try:
                sock = socket.create_connection((ip, self.port), timeout=self.timeout)
                try:
                    self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                except BaseException:
                    sock.close()
                    raise
                return
            except OSError as exc:
                last = exc
        raise last


class Browser:
    def __init__(self, host, settings):
        self.host = host
        self.settings = settings
        self.prefix = settings['prefix']
        self.addresses = public_addresses(host.split(':')[0])
        self.cookie = ''

    def request(self, path, method='GET', body=None, headers=None):
        conn = Relay(self.host, timeout=20)
        conn.addresses = self.addresses
        try:
            conn.request(method, path, body=body, headers=headers or {})
            res = conn.getresponse()
            digest = hashlib.sha256()
            while block := res.read(1024 * 1024):
                digest.update(block)
            return res.status, res.headers, digest.hexdigest()
        finally:
            conn.close()

    def login(self, path):
        status, headers, _ = self.request(path)
        if status != 401 or 'no-store' not in headers.get('Cache-Control', ''):
            raise ValueError(f'Expected browser code challenge, got HTTP {status}')
        status, headers, _ = self.request(path, 'POST', urlencode({'code': self.settings['code']}), {
            'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + self.host})
        cookie = headers.get('Set-Cookie', '')
        if (status != 303 or headers.get('Location') != path or not cookie.startswith(COOKIE + '=')
                or not all(flag in cookie for flag in ('HttpOnly', 'Secure', 'Path=' + self.prefix, 'Max-Age='))):
            raise ValueError(f'Browser sign-in failed (HTTP {status})')
        self.cookie = cookie.split(';')[0]

    def check(self, path, expected=None):
        status, headers, digest = self.request(path, headers={'Cookie': self.cookie} if self.cookie else {})
        if (status != (200 if expected else 404)
                or headers.get('Referrer-Policy') != 'no-referrer'
                or headers.get('X-Content-Type-Options') != 'nosniff'
                or "frame-ancestors 'none'" not in headers.get('Content-Security-Policy', '')
                or 'no-store' not in headers.get('Cache-Control', '')):
            raise ValueError(f'Browser HTTPS verification failed (HTTP {status})')
        if expected and (digest != expected['sha'] or headers.get('Content-Type') != expected['type']):
            raise ValueError('HTTPS content did not match the staged file')
