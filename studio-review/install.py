"""Install the owner-only review service on the Studio. Dry run unless --apply."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import tempfile
import time

from review import ROOT, PORT, BACKEND, TAILSCALE, identity, route, check, tailscale
from browser import ACCESS, WEB_PORT, Browser, configure, load_access, web_route

HERE = Path(__file__).resolve().parent
LABEL = 'com.ashley.studio-review'
PLIST = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
DOMAIN = f'gui/{os.getuid()}'
JOB = DOMAIN + '/' + LABEL
LOG = Path.home() / 'factory/logs/studio-review.log'


def sandbox(node):
    return ['/usr/bin/env', '-i', 'PATH=/usr/bin:/bin', '/usr/bin/sandbox-exec',
            '-D', 'NODE=' + node, '-D', 'SERVER=' + str(HERE / 'server.cjs'),
            '-D', 'DATA=' + str(ROOT), '-D', 'LOG=' + str(LOG),
            '-f', str(HERE / 'review.sb'), node, '--no-addons', '--no-global-search-paths']


def probe(node):
    cmd = sandbox(node) + ['-e', (HERE / 'probe.cjs').read_text(),
                          str(Path.home()), str(ROOT), str(HERE / 'server.cjs'), tempfile.gettempdir()]
    result = subprocess.check_output(cmd, cwd='/', timeout=10, text=True)
    if not result.startswith('Sandbox verified:'):
        raise RuntimeError('Missing sandbox probe result')
    print(result.strip())


def install(apply):
    host, owner = identity()
    configured = route(host, allow_missing=True)
    web = host.split(':')[0] + ':' + WEB_PORT
    prefix = load_access()['prefix'] if ACCESS.exists() else None
    mapped = web_route(tailscale('serve', 'status'), web, prefix, BACKEND, allow_missing=True)
    node = str(Path(shutil.which('node')).resolve(strict=True))
    args = sandbox(node) + [str(HERE / 'server.cjs'), str(ROOT), host, owner]
    plist = plistlib.dumps(dict(Label=LABEL, ProgramArguments=args, RunAtLoad=True,
                                 KeepAlive=True, StandardErrorPath=str(LOG), Umask=0o077))
    if PLIST.exists() and PLIST.read_bytes() != plist:
        raise RuntimeError('LaunchAgent differs. Inspect before changing pinned account or runtime.')
    loaded = subprocess.run(['launchctl', 'print', JOB], capture_output=True).returncode == 0
    if loaded and not PLIST.exists():
        raise RuntimeError('Unexpected job with this label')
    if not loaded:
        with socket.socket() as s:
            s.bind(('127.0.0.1', 17847))
    if not apply:
        print(f'Would verify the sandbox, start {JOB} and check code-gated HTTPS on {web}')
        return
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True)
    if ROOT.is_symlink() or ROOT.stat().st_mode & 0o077 or ROOT.owner() != Path.home().owner():
        raise RuntimeError('Expected a private review directory')
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.touch(mode=0o600, exist_ok=True)
    probe(node)
    (ROOT / 'browser').mkdir(exist_ok=True)
    settings = configure(ROOT)
    if not PLIST.exists():
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        with PLIST.open('xb') as out:
            out.write(plist)
    if loaded:
        subprocess.run(['launchctl', 'kickstart', '-k', JOB], check=True)
    else:
        subprocess.run(['launchctl', 'bootstrap', DOMAIN, PLIST], check=True)
    for _ in range(50):
        try:
            with socket.create_connection(('127.0.0.1', 17847), timeout=1):
                break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError(f'Backend did not start. See {LOG}')
    if not configured and not route(host, allow_missing=True):
        subprocess.run([TAILSCALE, 'serve', '--bg', '--https=' + PORT, BACKEND], check=True, timeout=20)
    route(host)
    check(host, '/')
    prefix = settings['prefix']
    if not mapped and not web_route(tailscale('serve', 'status'), web, prefix, BACKEND, allow_missing=True):
        result = subprocess.run([TAILSCALE, 'funnel', '--bg', '--https=' + WEB_PORT,
                                 '--set-path=' + prefix, BACKEND], capture_output=True, timeout=20)
        if result.returncode:
            raise RuntimeError('Could not add the scoped browser route')
    web_route(tailscale('serve', 'status'), web, prefix, BACKEND)
    client = Browser(web, settings)
    if client.request('/')[0] != 404:
        raise RuntimeError('Expected the shared relay root to deny access')
    client.check(prefix)
    print('Browser route and legacy access verified. Run the live sign-in tests.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--apply', action='store_true')
    install(parser.parse_args().apply)
