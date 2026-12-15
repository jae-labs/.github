"""Offline behavior checks for the Markdown link advisory."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/check_links.py"
SPEC = importlib.util.spec_from_file_location("check_links", SCRIPT)
links = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(links)


class TestLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.lychee = links.Lychee("lychee", self.work)

    def test_selects_existing_changed_markdown_and_tracks_rename(self):
        for name in ("new.md", "updated.markdown", "renamed.md", "notes.txt"):
            (self.root / name).write_text("fixture")
        (self.root / "symlink.md").symlink_to(self.root / "new.md")
        entries = (
            b"A\0new.md\0M\0updated.markdown\0R100\0old.md\0renamed.md\0"
            b"M\0notes.txt\0A\0missing.md\0A\0symlink.md\0"
        )
        with patch.object(links.subprocess, "check_output", return_value=entries) as git:
            self.assertEqual(list(links.changed_docs(self.root)), [
                (None, "new.md"), ("updated.markdown", "updated.markdown"), ("old.md", "renamed.md")
            ])
        git.assert_called_once_with([
            "git", "diff", "--name-status", "-z", "--find-renames", "--diff-filter=AMRT",
            links.DIFF_BASE, "HEAD",
        ], cwd=self.root)

    def test_local_paths_keep_reports_comparable(self):
        self.assertEqual(links.local_path("nested/doc.md", self.root), "nested/doc.md")
        self.assertEqual(links.local_path((self.root / "a b.md").as_uri(), self.root), "a b.md")
        self.assertEqual(links.local_path(str(self.root.parent / "shared.md"), self.root), "../shared.md")

    def test_lychee_clears_ambient_tokens_and_uses_only_explicit_proxy(self):
        env = {"GH_TOKEN": "fixture", "GITHUB_TOKEN": "fixture", "LYCHEE_GITHUB_TOKEN": "fixture",
               "https_proxy": "old proxy", "PATH": "/bin"}
        with patch.dict(os.environ, env, clear=True):
            lychee = links.Lychee("lychee", self.work)
        self.assertEqual(lychee.env, {"PATH": "/bin", "NO_COLOR": "1"})
        with patch.object(links.subprocess, "run") as process:
            lychee.run(self.root, ["./doc.md"], "--dump", proxy="http://fixture.invalid")
        command = process.call_args.args[0]
        self.assertEqual(command[-3:], ["--dump", "--", "./doc.md"])
        self.assertEqual(process.call_args.kwargs["env"]["HTTPS_PROXY"], "http://fixture.invalid")
        self.assertNotIn("HTTPS_PROXY", lychee.env)

    def test_report_collects_failures_and_rejects_failed_or_missing_output(self):
        def fake_run(root, paths, *args, proxy):
            output = Path(args[args.index("--output") + 1])
            output.write_text(json.dumps({
                "error_map": {"src.md": [{"url": "missing.md"}]},
                "timeout_map": {"src.md": [{"url": "timedout.md"}]},
            }))
            return subprocess.CompletedProcess("fixture", 2)

        for local in (True, False):
            with self.subTest(local=local), patch.object(self.lychee, "run", side_effect=fake_run) as run:
                self.assertEqual(self.lychee.failures(self.root, ["src.md"], local=local),
                                 {("src.md", "missing.md"), ("src.md", "timedout.md")})
                self.assertIn("file" if local else "https", run.call_args.args)
        self.assertEqual(self.lychee.failures(self.root, []), set())
        for result in (0, 3):
            with patch.object(self.lychee, "run", return_value=subprocess.CompletedProcess("fixture", result)):
                with self.assertRaisesRegex(RuntimeError, r"did not produce a valid report"):
                    self.lychee.failures(self.root, ["src.md"])

    def test_local_check_reports_new_broken_links_and_always_removes_worktree(self):
        base = self.work / "base"
        base.mkdir()
        (base / "old.md").write_text("fixture")
        previous = {(str(base / "old.md"), str(base / "old-missing.md"))}
        current = {(str(self.root / "new.md"), str(self.root / "old-missing.md")),
                   (str(self.root / "new.md"), str(self.root / "new-missing.md"))}
        with (
            patch.object(links, "changed_docs", return_value=[("old.md", "new.md")]),
            patch.object(links, "git") as git,
            patch.object(self.lychee, "failures", side_effect=[previous, current]),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
            self.assertRaises(SystemExit) as result,
        ):
            links.local_check(self.root, self.lychee)
        self.assertEqual(result.exception.code, 1)
        self.assertIn("1 pre-existing failures ignored", stdout.getvalue())
        self.assertIn('"target": "new-missing.md"', stdout.getvalue())
        self.assertNotIn('"target": "old-missing.md"', stdout.getvalue())
        self.assertEqual(git.call_args.args, (self.root, "worktree", "remove", "--force", str(base)))

    def test_local_cli_exits_cleanly_when_no_docs_changed(self):
        with (
            patch.object(sys, "argv", [str(SCRIPT), "local", "lychee"]),
            patch.object(subprocess, "check_output", return_value=b""),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            runpy.run_path(str(SCRIPT), run_name="__main__")
        self.assertIn("No changed Markdown files", stdout.getvalue())

    def test_public_url_keeps_expected_links_without_fragments(self):
        fixtures = {
            "https://docs.python.org/3/library#types": "https://docs.python.org/3/library",
            "https://docs.python.org": "https://docs.python.org/",
            "https://github.com/jae-labs/skills": "https://github.com/jae-labs/skills",
            "https://example.invalid/docs": None,
            "http://docs.python.org/3": None,
            "https://github.com/example/docs": None,
            "https://docs.python.org/3?q=fixture": None,
            "https://[": None,
        }
        for raw, expected in fixtures.items():
            with self.subTest(raw=raw):
                self.assertEqual(links.public_url(raw), expected)

    def test_external_advisory_reports_only_urls_selected_for_check(self):
        (self.root / "docs.md").write_text("fixture")
        summary = self.work / "summary.md"
        urls = [f"https://docs.python.org/{n:03}" for n in range(251)]
        dump = subprocess.CompletedProcess("fixture", 0, stdout="\n".join(urls))
        failures = {("fixture", urls[0]), ("fixture", urls[-1])}
        with (
            patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}),
            patch.object(links, "git", return_value=b"docs.md\0"),
            patch.object(self.lychee, "run", return_value=dump),
            patch.object(self.lychee, "failures", return_value=failures),
            patch.object(links, "public_tunnel", return_value=contextlib.nullcontext("fixture")),
        ):
            links.external_report(self.root, self.lychee)
        self.assertEqual((self.work / "public-urls.txt").read_text().splitlines(), urls[:250])
        report = summary.read_text()
        self.assertIn("Found 251 allowlisted", report)
        self.assertIn(f"- {urls[0]}", report)
        self.assertNotIn(urls[-1], report)

    def test_external_advisory_handles_empty_extraction_and_errors(self):
        (self.root / "docs.md").write_text("fixture")
        summary = self.work / "summary.md"
        result = subprocess.CompletedProcess("fixture", 0, stdout="")
        with (
            patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}),
            patch.object(links, "git", return_value=b"docs.md\0"),
            patch.object(self.lychee, "run", return_value=result) as process,
        ):
            links.external_report(self.root, self.lychee)
            self.assertIn("Found 0 allowlisted", summary.read_text())
            process.return_value = subprocess.CompletedProcess("fixture", 1)
            with self.assertRaisesRegex(RuntimeError, "could not extract links"):
                links.external_report(self.root, self.lychee)


def address(ip):
    return socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443)


class TestTunnel(unittest.TestCase):
    request = b"CONNECT docs.python.org:443 HTTP/1.1\r\nHost: docs.python.org\r\n\r\n"

    def handler(self, request):
        handler = object.__new__(links.PublicTunnel)
        handler.rfile = io.BytesIO(request)
        handler.wfile = io.BytesIO()
        handler.connection = Mock()
        return handler

    def test_dns_lookup_fails_closed_for_empty_or_nonpublic_results(self):
        for results, error in (([], "no addresses"), ([address("127.0.0.1")], "non-public DNS result")):
            with patch.object(links.socket, "getaddrinfo", return_value=results):
                with self.assertRaisesRegex(OSError, error):
                    links.resolve_public("docs.python.org")
        expected = [address("192.0.2.10")]
        public = SimpleNamespace(is_global=True, is_multicast=False, is_reserved=False,
                                 is_loopback=False, is_link_local=False)
        # Documentation addresses cannot be classified as real public servers.
        # Stub the classifier, not the resolver's decision about its result.
        with (
            patch.object(links.socket, "getaddrinfo", return_value=expected),
            patch.object(links.ipaddress, "ip_address", return_value=public) as classify,
        ):
            self.assertEqual(links.resolve_public("docs.python.org"), expected)
        classify.assert_called_once_with("192.0.2.10")

    def test_incomplete_or_unrecognized_handshake_does_not_connect(self):
        requests = (
            b"GET / HTTP/1.1\r\n\r\n",
            b"CONNECT example.invalid:443 HTTP/1.1\r\n\r\n",
            b"CONNECT docs.python.org:443 HTTP/1.1\r\n",
            b"CONNECT docs.python.org:443 HTTP/1.1\r\n" + b"Fixture: data\r\n" * 32,
            b"\xff\r\n",
        )
        with patch.object(links, "resolve_public") as lookup:
            for request in requests:
                with self.subTest(request=request[:48]):
                    handler = self.handler(request)
                    handler.handle()
                    self.assertEqual(handler.wfile.getvalue(), b"")
        lookup.assert_not_called()

    def test_forwards_both_directions_on_validated_ip_and_stops_on_eof(self):
        handler = self.handler(self.request)
        handler.connection.recv.side_effect = [b"request", b""]
        rejected = Mock()
        rejected.connect.side_effect = OSError("unavailable")
        upstream = Mock()
        upstream.recv.return_value = b"response"
        with (
            patch.object(links, "resolve_public", return_value=[address("192.0.2.10"), address("192.0.2.11")]),
            patch.object(links.socket, "socket", side_effect=[contextlib.nullcontext(rejected), contextlib.nullcontext(upstream)]),
            patch.object(links.select, "select", side_effect=[
                ([handler.connection, upstream], [], []), ([handler.connection], [], []),
            ]),
        ):
            handler.handle()
        self.assertEqual(handler.wfile.getvalue(), b"HTTP/1.1 200 Connection Established\r\n\r\n")
        rejected.connect.assert_called_once_with(("192.0.2.10", 443))
        upstream.connect.assert_called_once_with(("192.0.2.11", 443))
        upstream.sendall.assert_called_once_with(b"request")
        handler.connection.sendall.assert_called_once_with(b"response")

    def test_inactive_validated_connection_times_out_cleanly(self):
        handler = self.handler(self.request)
        upstream = Mock()
        with (
            patch.object(links, "resolve_public", return_value=[address("192.0.2.10")]),
            patch.object(links.socket, "socket", return_value=contextlib.nullcontext(upstream)),
            patch.object(links.select, "select", return_value=([], [], [])),
        ):
            handler.handle()
        upstream.recv.assert_not_called()
        handler.connection.recv.assert_not_called()

    def test_proxy_context_starts_and_stops_its_worker(self):
        server = Mock(server_address=("127.0.0.1", 5793))
        worker = Mock()
        factory = Mock()

        class TestServer:
            def __init__(self, address, handler):
                factory(address, handler)

            def __enter__(self):
                return server

            def __exit__(self, *_):
                pass

        with (
            patch.object(links.socketserver, "ThreadingTCPServer", TestServer),
            patch.object(links.threading, "Thread", return_value=worker) as spawn,
        ):
            with links.public_tunnel() as proxy:
                self.assertEqual(proxy, "http://127.0.0.1:5793")
                worker.start.assert_called_once()
                server.shutdown.assert_not_called()
        factory.assert_called_once_with(("127.0.0.1", 0), links.PublicTunnel)
        spawn.assert_called_once_with(target=server.serve_forever, daemon=True)
        server.shutdown.assert_called_once()
        worker.join.assert_called_once()


if __name__ == "__main__":
    unittest.main()
