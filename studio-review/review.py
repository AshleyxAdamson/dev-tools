"""Publish explicit, immutable copies for review via the Studio's private HTTPS route."""
import argparse
import base64
import errno
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit
from browser import Browser, WEB_PORT, active_access, configure, load_access, web_route

ROOT = Path.home() / 'factory/data/studio-review'
BACKEND = 'http://127.0.0.1:17847'
PORT = '8446'
TYPES = {
    'html': 'text/html; charset=utf-8', 'htm': 'text/html; charset=utf-8',
    'css': 'text/css; charset=utf-8', 'js': 'text/javascript; charset=utf-8',
    'pdf': 'application/pdf', 'txt': 'text/plain; charset=utf-8',
    'md': 'text/plain; charset=utf-8', 'png': 'image/png', 'gif': 'image/gif',
    'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp', 'avif': 'image/avif',
    'svg': 'image/svg+xml', 'mp4': 'video/mp4', 'webm': 'video/webm', 'mov': 'video/quicktime',
    'mp3': 'audio/mpeg', 'm4a': 'audio/mp4', 'wav': 'audio/wav', 'ogg': 'audio/ogg',
    'woff2': 'font/woff2', 'woff': 'font/woff',
}
DOWNLOADS = {'docx', 'xlsx', 'pptx', 'csv', 'tsv', 'zip', 'numbers', 'pages', 'rtf', 'epub'}
TAILSCALE = '/opt/homebrew/bin/tailscale'


def tailscale(*args):
    return json.loads(subprocess.check_output([TAILSCALE, *args, '--json'], timeout=10))


def identity():
    state = tailscale('status')
    me = state['Self']
    login = state['User'][str(me['UserID'])]['LoginName']
    dns = me['DNSName'].rstrip('.')
    if (state['BackendState'] != 'Running' or not login or me.get('Tags')
            or not re.fullmatch(r'[a-z0-9.-]+\.ts\.net', dns)):
        raise ValueError('Expected a connected, user-owned Studio on Tailscale')
    return dns + ':' + PORT, hashlib.sha256(login.encode()).hexdigest()


def route(host, *, allow_missing=False):
    state = tailscale('serve', 'status') or {}
    tcp = state.get('TCP', {}).get(PORT)
    web = {k: v for k, v in state.get('Web', {}).items() if k.endswith(':' + PORT)}
    public = any(v and k.endswith(':' + PORT) for k, v in state.get('AllowFunnel', {}).items())
    if allow_missing and not (tcp or web or public):
        return False
    if public or tcp != {'HTTPS': True} or web != {host: {'Handlers': {'/': {'Proxy': BACKEND}}}}:
        raise ValueError('Expected dedicated private Serve route on 8446. Check studio-review/README.md')
    return True


class Scripts(HTMLParser):
    """Authorize only inline code present at publication, including event handlers."""
    def __init__(self):
        super().__init__()
        self.hashes = set()
        self.script = False

    def record(self, value):
        sha = hashlib.sha256(value.encode()).digest()
        self.hashes.add(base64.b64encode(sha).decode())

    def handle_starttag(self, tag, attrs):
        self.script = tag == 'script'
        for key, value in attrs:
            if key.startswith('on') and value:
                self.record(value)
            if key in ('src', 'href', 'poster', 'action', 'srcset') and value and re.search(
                    r'(?i)(?:file:|(?:^|//)(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?=[:/?#]|$)|^/Users/)', value.strip()):
                raise ValueError('Remove Studio-only HTML references before publishing')

    def handle_endtag(self, tag):
        if tag == 'script':
            self.script = False

    def handle_data(self, data):
        if self.script:
            self.record(data)


def stage(files, directory):
    if any('..' in Path(source).parts for source in files):
        raise ValueError('Use direct file paths without parent traversal')
    root = Path(os.path.abspath(files[0])).parent
    # Pin the bundle even if a build replaces it while we are copying assets.
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            return copy_bundle(files, directory, root, fd)
        finally:
            os.close(fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('Symlink in review bundle') from exc
        raise


def copy_bundle(files, directory, root, fd):
    manifest = {}
    for source in files:
        path = Path(os.path.abspath(source))
        relative = path.relative_to(root)
        name = relative.as_posix()
        ext = path.suffix.lower()[1:]
        if (not relative.parts or any(part.startswith('.') for part in relative.parts)
                or re.search(r'[\x00-\x1f\x7f\\]', name) or name in manifest
                or (ext not in TYPES and ext not in DOWNLOADS)):
            raise ValueError('Expected distinct, supported, visible output files beneath the first file’s folder')
        # macOS checks every component at open time, including nested folders.
        flags = os.O_RDONLY | os.O_NOFOLLOW_ANY | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), 'rb') as src:
            info = os.fstat(src.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_size:
                raise ValueError('Only non-empty regular files without hard links can be published')
            temp = directory / 'incoming'
            with temp.open('xb') as dest:
                shutil.copyfileobj(src, dest)
        with temp.open('rb') as f:
            sha = hashlib.file_digest(f, 'sha256').hexdigest()
        scripts = Scripts()
        if ext in ('html', 'htm'):
            scripts.feed(temp.read_text(encoding='utf-8'))
            scripts.close()
            if len(scripts.hashes) > 160:
                raise ValueError('Consolidate inline scripts or handlers into a local script')
        temp.replace(directory / sha)
        manifest[name] = dict(sha=sha, type=TYPES.get(ext, 'application/octet-stream'),
                              download=ext in DOWNLOADS, scripts=sorted(scripts.hashes))
    (directory / 'manifest.json').write_text(json.dumps(manifest))
    return manifest


def check(host, path, expected=None):
    conn = http.client.HTTPSConnection(host, timeout=20)
    try:
        conn.request('GET', path)
        res = conn.getresponse()
        if (res.status != (200 if expected else 404)
                or res.getheader('Referrer-Policy') != 'no-referrer'
                or res.getheader('X-Content-Type-Options') != 'nosniff'
                or "frame-ancestors 'none'" not in res.getheader('Content-Security-Policy', '')
                or 'no-store' not in res.getheader('Cache-Control', '')):
            raise ValueError(f'Private HTTPS verification failed (HTTP {res.status})')
        if expected:
            digest = hashlib.sha256()
            while block := res.read(1024 * 1024):
                digest.update(block)
            if digest.hexdigest() != expected['sha'] or res.getheader('Content-Type') != expected['type']:
                raise ValueError('HTTPS content did not match the staged file')
    finally:
        conn.close()


def browser_route():
    host, _ = identity()
    web = host.split(':')[0] + ':' + WEB_PORT
    settings = active_access(ROOT)
    web_route(tailscale('serve', 'status'), web, settings['prefix'], BACKEND)
    return Browser(web, settings)


def publish(files):
    client = browser_route()
    client.check(client.prefix)
    token = secrets.token_hex(24)
    base = client.prefix + token + '/'
    # The web service cannot look up pre-existing tailnet-only snapshots.
    target = ROOT / 'browser' / token
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        draft = Path(tmp)
        manifest = stage(files, draft)
        draft.rename(target)
    entry = base + quote(next(iter(manifest)))
    try:
        client.login(entry)
        for name, item in manifest.items():
            client.check(base + quote(name), item)
        web_route(tailscale('serve', 'status'), client.host, client.prefix, BACKEND)
    except BaseException:
        shutil.rmtree(target)
        raise
    return 'https://' + client.host + entry


def revoke(url):
    host, _ = identity()
    parts = urlsplit(url)
    if parts.scheme != 'https':
        raise ValueError('Expected a Studio review URL')
    if parts.netloc == host:
        prefix, folder = '/', ROOT
    elif parts.netloc == host.split(':')[0] + ':' + WEB_PORT:
        prefix, folder = load_access()['prefix'], ROOT / 'browser'
    else:
        raise ValueError('Expected a Studio review URL')
    match = re.fullmatch(re.escape(prefix) + r'([a-f0-9]{48})/[^?#]+', parts.path)
    if not match:
        raise ValueError('Expected a Studio review URL')
    target = folder / match[1]
    if not (target / 'manifest.json').is_file():
        raise ValueError('Unknown review')
    shutil.rmtree(target)
    if parts.netloc == host:
        route(host)
        check(host, parts.path)
    else:
        browser_route().check(parts.path)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--code', action='store_true', help='show the private code to the owner')
    parser.add_argument('--rotate-code', action='store_true', help='replace the code and sign out all browsers')
    parser.add_argument('--revoke', metavar='URL', help='remove the entire review and verify 404')
    parser.add_argument('files', nargs='*', help='entry file followed by each required asset')
    args = parser.parse_args()
    if sum(map(bool, (args.revoke, args.files, args.code, args.rotate_code))) != 1:
        parser.error('supply files or exactly one management action')
    try:
        if args.code or args.rotate_code:
            settings = configure(ROOT, rotate=True) if args.rotate_code else active_access(ROOT)
            code = settings['code']
            print('-'.join(code[i:i+4] for i in range(0, len(code), 4)))
        elif args.revoke:
            revoke(args.revoke)
            print('Removed and verified offline.')
        else:
            print(publish(args.files))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        parser.exit(1, f'studio-review: {exc}\n')


if __name__ == '__main__':
    main()
