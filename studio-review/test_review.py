"""Unit tests use a temporary data store. STUDIO_LIVE=1 also tests the installed service."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

import review
import browser


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / 'published'
        self.root.mkdir()
        self.entry = self.folder / 'Review + café.html'
        self.entry.write_text('<script>console.log(1)</script><button onclick="this.remove()">Go</button>')
        self.side = self.folder / 'a b' / 'theme.css'
        self.side.parent.mkdir()
        self.side.write_text('body {color: teal}')
        self.other = self.folder / 'private.txt'
        self.other.write_text('unrelated')

    def test_only_named_copies(self):
        m = review.stage([self.entry, self.side], self.root)
        self.assertEqual(list(m), [self.entry.name, 'a b/theme.css'])
        self.assertEqual(len(m[self.entry.name]['scripts']), 2)
        self.assertEqual(len(list(self.root.iterdir())), 3)
        self.side.write_text('changed')
        self.assertEqual((self.root / m['a b/theme.css']['sha']).read_text(), 'body {color: teal}')

    def test_sources(self):
        for name in ['.hidden.txt', 'credentials.env', 'private.key']:
            f = self.folder / name
            f.write_text('skip')
            with self.assertRaises(ValueError):
                review.stage([f], self.root)
        linked = self.folder / 'link.txt'
        linked.symlink_to(self.other)
        with self.assertRaises(ValueError):
            review.stage([linked], self.root)
        linked.unlink()
        linked.hardlink_to(self.other)
        with self.assertRaises(ValueError):
            review.stage([linked], self.root)
        folder = self.folder / 'assets'
        folder.symlink_to(self.side.parent)
        with self.assertRaises(ValueError):
            review.stage([self.entry, folder / self.side.name], self.root)
        with self.assertRaises(ValueError):
            review.stage([self.side, self.entry], self.root)
        with self.assertRaises(ValueError):
            review.stage([self.folder], self.root)
        with self.assertRaises(ValueError):
            review.stage([folder / '..' / self.other.name], self.root)

    def test_replaced_asset_directory_cannot_redirect_copy(self):
        private = self.folder / 'unrelated'
        private.mkdir()
        (private / self.side.name).write_text('not for publication')
        original_open = os.open

        def swap_at_open(path, *args, **kwargs):
            if Path(path).name == self.side.name:
                self.side.parent.rename(self.folder / 'old')
                self.side.parent.symlink_to(private)
            return original_open(path, *args, **kwargs)

        with patch.object(os, 'open', side_effect=swap_at_open), self.assertRaisesRegex(ValueError, 'Symlink'):
            review.stage([self.entry, self.side], self.root)
        self.assertEqual([f.read_bytes() for f in self.root.iterdir()], [self.entry.read_bytes()])

    def test_local_references(self):
        for url in ('http://127.0.0.1:8000', 'http://localhost/page', 'file:///Users/local', '/Users/me/a'):
            self.entry.write_text(f'<img src="{url}">')
            with tempfile.TemporaryDirectory() as draft, self.assertRaises(ValueError):
                review.stage([self.entry], Path(draft))

    def test_private_route_only(self):
        host = 'example.ts.net:' + review.PORT
        cfg = dict(TCP={review.PORT: {'HTTPS': True}}, Web={host: {'Handlers': {'/': {'Proxy': review.BACKEND}}}})
        with patch.object(review, 'tailscale', return_value=cfg):
            self.assertTrue(review.route(host))
            cfg['AllowFunnel'] = {host: True}
            with self.assertRaises(ValueError):
                review.route(host, allow_missing=True)
            del cfg['AllowFunnel']
            cfg['Web'][host]['Handlers']['/x'] = {'Proxy': 'unrelated'}
            with self.assertRaises(ValueError):
                review.route(host, allow_missing=True)

    def test_browser_route_is_scoped(self):
        host = 'example.ts.net:' + browser.WEB_PORT
        prefix = '/reviews-' + 'a' * 48 + '/'
        handlers = {'/unrelated/': {'Proxy': 'http://127.0.0.1:1234'}}
        cfg = dict(TCP={browser.WEB_PORT: {'HTTPS': True}}, Web={host: {'Handlers': handlers}},
                   AllowFunnel={host: True})
        self.assertFalse(browser.web_route(cfg, host, prefix, review.BACKEND, allow_missing=True))
        handlers[prefix] = {'Proxy': review.BACKEND}
        self.assertTrue(browser.web_route(cfg, host, prefix, review.BACKEND))
        cfg['AllowFunnel'][host] = False
        with self.assertRaises(ValueError):
            browser.web_route(cfg, host, prefix, review.BACKEND, allow_missing=True)
        cfg['AllowFunnel'][host] = True
        handlers['/'] = {'Proxy': review.BACKEND}
        with self.assertRaises(ValueError):
            browser.web_route(cfg, host, prefix, review.BACKEND, allow_missing=True)

    def test_code_separation_and_rotation(self):
        access = self.folder / 'credentials'
        with patch.object(browser, 'ACCESS', access):
            settings = browser.configure(self.root)
            self.assertFalse(access.stat().st_mode & 0o077)
            self.assertEqual(browser.configure(self.root), settings)
            data = (self.root / '.browser.json').read_text()
            self.assertNotIn(settings['code'], data)
            rotated = browser.configure(self.root, rotate=True)
            self.assertNotEqual(settings['code'], rotated['code'])
            self.assertNotEqual((self.root / '.browser.json').read_text(), data)
            self.assertEqual(settings['prefix'], rotated['prefix'])

    def test_public_resolution(self):
        with patch.object(browser.subprocess, 'run') as run:
            run.return_value.stdout = '100.65.12.13\n127.0.0.1\n10.0.0.1\n'
            with self.assertRaises(ValueError):
                browser.public_addresses('invalid.example')

    def test_interrupted_rotation_disables_old_sessions_until_retry(self):
        access = self.folder / 'credentials'
        verifier = self.root / '.browser.json'
        replace = os.replace
        with patch.object(browser, 'ACCESS', access):
            previous = browser.configure(self.root)
            for failed_file in (access, verifier):
                def fail(source, dest):
                    if dest == failed_file:
                        raise OSError('simulated write failure')
                    replace(source, dest)

                with patch.object(os, 'replace', fail), self.assertRaisesRegex(ValueError, 'disabled'):
                    browser.configure(self.root, rotate=True)
                self.assertFalse(verifier.exists())
                with self.assertRaisesRegex(ValueError, 'out of sync'):
                    browser.active_access(self.root)
                with self.assertRaisesRegex(ValueError, 'out of sync'):
                    browser.configure(self.root)
                restored = browser.configure(self.root, rotate=True)
                self.assertEqual(browser.active_access(self.root), restored)
                self.assertNotEqual(restored['code'], previous['code'])
                self.assertEqual(restored['prefix'], previous['prefix'])
                previous = restored

    def test_no_failed_publication(self):
        (self.root / 'browser').mkdir()
        with (patch.object(review, 'ROOT', self.root), patch.object(review, 'browser_route') as route):
            route.return_value.prefix = '/testing/'
            route.return_value.check.side_effect = [None, ValueError('bad')]
            with self.assertRaisesRegex(ValueError, 'bad'):
                review.publish([self.entry])
            self.assertEqual(list((self.root / 'browser').iterdir()), [])

    @unittest.skipUnless(os.getenv('STUDIO_LIVE') == '1', 'installed Studio check')
    def test_app_sign_in(self):
        registry = review.ROOT / '.apps.json'
        if not registry.exists():
            self.skipTest('No registered apps')
        client = review.browser_route()
        signin = client.prefix + 'session/'
        self.assertEqual(client.request(signin + '0' * 64)[0], 404)
        for path in json.loads(registry.read_text()):
            endpoint = signin + hashlib.sha256(path.encode()).hexdigest()
            self.assertEqual(client.request(endpoint)[0], 401)
            self.assertEqual(client.request(endpoint + '?next=/')[0], 404)
            self.assertEqual(client.request(endpoint, headers={'Cookie': browser.COOKIE + '=invalid'})[0], 401)
            self.assertEqual(client.request(endpoint, 'POST', 'code=invalid', {
                'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://bad.invalid'})[0], 403)
            status, headers, _ = client.request(endpoint, 'POST', urlencode({'code': client.settings['code']}), {
                'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + client.host})
            self.assertEqual(status, 303)
            self.assertTrue(headers.get('Location') == path + '?studio=1')
            cookies = headers.get_all('Set-Cookie', [])
            master = next(c for c in cookies if c.startswith(browser.COOKIE + '='))
            self.assertTrue('Path=' + client.prefix + ';' in master)
            status, reply, _ = client.request(endpoint, headers={'Cookie': master.split(';')[0]})
            self.assertEqual(status, 303)
            for response in (headers, reply):
                ticket = next(c for c in response.get_all('Set-Cookie', []) if c.startswith('__Secure-studioApp='))
                self.assertTrue(all(flag in ticket for flag in ('Path=' + path + ';', 'HttpOnly', 'Secure', 'SameSite=Lax')))
                self.assertTrue(ticket.split('=')[1][:10] == master.split('=')[1][:10])
                self.assertEqual(client.request(endpoint, headers={'Cookie': ticket.split(';')[0]})[0], 401)

    @unittest.skipUnless(os.getenv('STUDIO_LIVE') == '1', 'installed Studio check')
    def test_https_and_denials(self):
        url = review.publish([self.entry, self.side])
        p = urlsplit(url)
        prefix = p.path.rsplit('/', 1)[0] + '/'
        client = review.browser_route()

        def request(path, expected, method='GET', body=None, headers=None):
            h = {'Cookie': client.cookie} if client.cookie else {}
            status, response, digest = client.request(path, method, body, {**h, **(headers or {})})
            self.assertEqual(status, expected)
            self.assertEqual(response.get('X-Frame-Options'), 'DENY')
            self.assertIn("default-src 'none'", response.get('Content-Security-Policy', ''))
            return digest

        try:
            request(p.path, 401)
            request(p.path, 401, headers={'Tailscale-User-Login': 'fake'})
            request(prefix + 'a%20b/theme.css', 401)
            request(p.path, 401, headers={'Cookie': browser.COOKIE + '=fake', 'Range': 'bytes=0-2'})
            form = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + client.host}
            request(p.path, 403, 'POST', 'code=invalid', {**form, 'Origin': 'null'})
            request(p.path, 403, 'POST', 'code=invalid', {**form, 'Origin': 'https://bad.invalid'})
            request(p.path, 401, 'POST', 'code=invalid', {**form, 'Origin': 'null', 'Sec-Fetch-Site': 'same-origin'})
            request(p.path, 403, 'POST', 'x' * 257, form)
            client.login(p.path)
            cookie = client.cookie
            client.cookie = cookie[:-1] + ('a' if cookie[-1] != 'a' else 'b')
            request(p.path, 401)
            client.cookie = cookie
            for path in [client.prefix, prefix, prefix + 'private.txt', prefix + 'manifest.json',
                         prefix + '%2e%2e%2fprivate.txt', prefix + '%2fetc%2fpasswd', prefix + '%00']:
                request(path, 404)
            request(p.path, 405, method='PUT', body='x')
            request(p.path, 405, body='x')
            request(p.path, 416, headers={'Range': 'bytes=99999-'})
            sha = lambda b: hashlib.sha256(b).hexdigest()
            self.assertEqual(request(p.path, 206, headers={'Range': 'bytes=0-2'}), sha(b'<sc'))
            self.assertEqual(request(p.path, 200, method='HEAD'), sha(b''))
            self.assertEqual(request(p.path, 200), sha(self.entry.read_bytes()))
            self.assertEqual(request(prefix + 'a%20b/theme.css', 200), sha(self.side.read_bytes()))
        finally:
            review.revoke(url)
        request(prefix + 'a%20b/theme.css', 404)


if __name__ == '__main__':
    unittest.main()
