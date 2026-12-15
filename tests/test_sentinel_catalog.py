"""Exercise the reporting step against loopback HTTP responses only."""

import json
import re
import subprocess
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/repo-sentinel-scan.yml'
VALID = b'{"dateReleased":"2026-01-01","vulnerabilities":[{"cveID":"CVE-2026-1000"}]}'


class CatalogTest(unittest.TestCase):
    def exercise(self, responses, expected, available=True):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append(self.path)
                code, body, retry = responses.pop(0) if responses else (400, b'', None)
                self.send_response(code)
                if retry:
                    self.send_header('Retry-After', retry)
                self.end_headers()
                self.wfile.write(body)

        block = WORKFLOW.read_text().split('- name: Download CISA KEV catalog', 1)[1]
        script = textwrap.dedent(block.split('run: |', 1)[1].split('      - name:', 1)[0])
        with HTTPServer(('127.0.0.1', 0), Handler) as server, tempfile.TemporaryDirectory() as tmp:
            base = f'http://127.0.0.1:{server.server_port}'
            for endpoint in ('primary', 'mirror'):
                script, n = re.subn(r'https://[^\s]+', f'{base}/{endpoint}', script, count=1)
                self.assertEqual(n, 1)
            self.assertNotIn('https://', script)
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            output = Path(tmp) / 'cisa-kev.json'
            output.write_text('stale')
            try:
                result = subprocess.run(['bash', '-c', script], cwd=tmp, capture_output=True, timeout=12, check=True)
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(calls, expected)
            self.assertFalse(list(Path(tmp).glob('kev.*')))
            if available:
                self.assertEqual(json.loads(output.read_bytes()), json.loads(VALID))
            else:
                self.assertFalse(output.exists())
                self.assertIn(b'unknown', result.stdout)

    def test_transient_errors(self):
        for status in (500, 429):
            with self.subTest(status=status):
                self.exercise([(status, b'', '1'), (200, VALID, None)], ['/primary', '/primary'])

    def test_fallback(self):
        for failure in [(400, b'', None), (429, b'', '1800'), (200, b'{}', None), (200, b'bad', None)]:
            with self.subTest(failure=failure):
                self.exercise([failure, (200, VALID, None)], ['/primary', '/mirror'])

    def test_both_unavailable(self):
        self.exercise([(404, b'', None), (403, b'', None)], ['/primary', '/mirror'], available=False)
