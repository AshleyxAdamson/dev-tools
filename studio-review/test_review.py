"""Unit tests use a temporary data store. STUDIO_LIVE=1 also tests the installed service."""
import http.client
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import review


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

    def test_no_failed_publication(self):
        with (patch.object(review, 'ROOT', self.root), patch.object(review, 'identity', return_value=('host', 'user')),
              patch.object(review, 'route'), patch.object(review, 'check', side_effect=[None, ValueError('bad')])):
            with self.assertRaisesRegex(ValueError, 'bad'):
                review.publish([self.entry])
            self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.getenv('STUDIO_LIVE') == '1', 'installed Studio check')
    def test_https_and_denials(self):
        url = review.publish([self.entry, self.side])
        p = urlsplit(url)
        prefix = p.path.rsplit('/', 1)[0] + '/'

        def request(path, expected, method='GET', body=None, headers=None, local=False):
            conn = (http.client.HTTPConnection('127.0.0.1', 17847, timeout=5) if local
                    else http.client.HTTPSConnection(p.netloc, timeout=5))
            try:
                conn.request(method, path, body=body, headers={'Host': p.netloc, **(headers or {})})
                r = conn.getresponse()
                self.assertEqual(r.status, expected)
                self.assertEqual(r.getheader('X-Frame-Options'), 'DENY')
                self.assertIn("default-src 'none'", r.getheader('Content-Security-Policy'))
                return r.read()
            finally:
                conn.close()

        try:
            for path in ['/', prefix, prefix + 'private.txt', prefix + 'manifest.json',
                         prefix + '%2e%2e%2fprivate.txt', prefix + '%2fetc%2fpasswd', prefix + '%00']:
                request(path, 404)
            request(p.path, 404, local=True)
            request(p.path, 404, headers={'Tailscale-User-Login': 'wrong'}, local=True)
            request(p.path, 405, method='POST', body='x')
            request(p.path, 405, body='x')
            request(p.path, 416, headers={'Range': 'bytes=99999-'})
            self.assertEqual(request(p.path, 206, headers={'Range': 'bytes=0-2'}), b'<sc')
            self.assertEqual(request(p.path, 200, method='HEAD'), b'')
            self.assertEqual(request(p.path, 200, headers={'Tailscale-User-Login': 'fake'}), self.entry.read_bytes())
            self.assertEqual(request(prefix + 'a%20b/theme.css', 200), self.side.read_bytes())
        finally:
            review.revoke(url)
        request(prefix + 'a%20b/theme.css', 404)


if __name__ == '__main__':
    unittest.main()
