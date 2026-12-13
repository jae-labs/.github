#!/usr/bin/env python3
"""Check changed Markdown locally and produce a restricted public-link report."""

import argparse
from contextlib import contextmanager
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import socketserver
import subprocess
import tempfile
import threading
from urllib.parse import unquote, urlsplit, urlunsplit

DIFF_BASE = os.environ.get("DOCS_BASE_SHA", "HEAD^1")
MARKDOWN = {".md", ".markdown"}
PUBLIC_HOSTS = {
    "docs.github.com",
    "developer.mozilla.org",
    "docs.python.org",
    "www.w3.org",
    "platform.openai.com",
    "developers.openai.com",
    "agentskills.io",
    "skills.sh",
}
PUBLIC_GITHUB_REPOS = {
    "jae-labs/.github",
    "jae-labs/skills",
    "anthropics/skills",
    "openai/skills",
    "vercel-labs/skills",
    "lycheeverse/lychee",
}
DESTINATIONS = PUBLIC_HOSTS | {"github.com"}
SAFE_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")


def git(cwd, *args):
    return subprocess.check_output(["git", *args], cwd=cwd)


def markdown(path):
    return Path(path).suffix.lower() in MARKDOWN


def safe_input(root, name):
    path = root / name
    return path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root)


def changed_docs(root):
    data = git(root, "diff", "--name-status", "-z", "--find-renames",
               "--diff-filter=AMRT", DIFF_BASE, "HEAD")
    parts = iter(os.fsdecode(data).split("\0"))
    for status in parts:
        if not status:
            break
        old = next(parts)
        new = next(parts) if status.startswith("R") else old
        if markdown(new) and safe_input(root, new):
            yield (old if not status.startswith("A") and markdown(old) else None, new)


class Lychee:
    def __init__(self, binary, temp):
        self.binary = binary
        self.temp = temp
        self.config = temp / "empty.toml"
        self.config.touch()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.lower().endswith("_proxy") and k not in {
                        "GITHUB_TOKEN", "GH_TOKEN", "LYCHEE_GITHUB_TOKEN"
                    }}
        self.env["NO_COLOR"] = "1"

    def run(self, root, paths, *options, proxy=None):
        env = self.env.copy()
        if proxy:
            env["HTTPS_PROXY"] = proxy
        return subprocess.run(
            [self.binary, "--config", str(self.config), "--no-progress",
             *options, "--", *paths],
            cwd=root, env=env, text=True, capture_output=True, check=False,
        )

    def failures(self, root, files, *, local=False, proxy=None):
        if not files:
            return set()
        output = self.temp / ("local.json" if local else "external.json")
        output.unlink(missing_ok=True)
        args = ["--format", "json", "--output", str(output)]
        if local:
            args += ["--offline", "--scheme", "file"]
        else:
            args += ["--scheme", "https", "--exclude-all-private", "--max-redirects", "0",
                     "--max-retries", "0", "--max-concurrency", "8", "--timeout", "12"]
        result = self.run(root, files, *args, proxy=proxy)
        # Lychee emits JSON for a successful scan or a scan that found bad links.
        if result.returncode not in (0, 2) or not output.is_file():
            raise RuntimeError(f"Lychee did not produce a valid report (exit {result.returncode})")
        report = json.loads(output.read_text())
        return {(source, item["url"]) for name in ("error_map", "timeout_map")
                for source, items in report[name].items() for item in items}


def local_path(value, root):
    if value.startswith("file:"):
        value = unquote(urlsplit(value).path)
    path = Path(value)
    try:
        return path.relative_to(root).as_posix() if path.is_absolute() else path.as_posix()
    except ValueError:
        # Keep identical relative destinations comparable between the two worktrees.
        return os.path.relpath(path, root)


def local_check(root, lychee):
    pairs = list(changed_docs(root))
    if not pairs:
        print("No changed Markdown files to check.")
        return
    base = lychee.temp / "base"
    git(root, "worktree", "add", "--detach", str(base), DIFF_BASE)
    try:
        prior = {old: new for old, new in pairs if old and safe_input(base, old)}
        previous = {
            (prior.get(local_path(source, base), local_path(source, base)), local_path(url, base))
            for source, url in lychee.failures(base, [f"./{p}" for p in prior], local=True)
        }
        present = {
            (local_path(source, root), local_path(url, root))
            for source, url in lychee.failures(root, [f"./{p}" for _, p in pairs], local=True)
        }
    finally:
        git(root, "worktree", "remove", "--force", str(base))
    introduced = present - previous
    print(f"Checked {len(pairs)} Markdown files; {len(present & previous)} pre-existing failures ignored.")
    for source, target in sorted(introduced):
        # JSON encoding avoids passing raw document contents as Actions log commands.
        print("Broken local link:", json.dumps({"source": source, "target": target}))
    if introduced:
        raise SystemExit(1)


def public_url(raw):
    try:
        u = urlsplit(raw)
        host = u.hostname
        path = u.path or "/"
        if (u.scheme != "https" or host not in DESTINATIONS or u.netloc.lower() != host
                or u.query or not SAFE_PATH.fullmatch(path)
                or any(p in (".", "..") for p in path.split("/"))):
            return None
        if host == "github.com" and "/".join(path.lower().split("/")[1:3]) not in PUBLIC_GITHUB_REPOS:
            return None
        # Fragments never travel to a server and do not belong in the public report.
        return urlunsplit(("https", host, path, "", ""))
    except ValueError:
        return None


def resolve_public(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise OSError("no addresses")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise OSError("non-public DNS result")
    return addresses


class PublicTunnel(socketserver.StreamRequestHandler):
    """CONNECT proxy that validates DNS and connects to the same vetted literal IP."""
    timeout = 15

    def handle(self):
        try:
            request = self.rfile.readline(512).decode("ascii").split()
            if len(request) != 3 or request[0] != "CONNECT":
                return
            host, sep, port = request[1].rpartition(":")
            if sep != ":" or port != "443" or host not in DESTINATIONS:
                return
            for _ in range(32):
                header = self.rfile.readline(2048)
                if header == b"\r\n":
                    break
                if not header:
                    return
            else:
                return
            for family, kind, proto, _, sockaddr in resolve_public(host):
                with socket.socket(family, kind, proto) as upstream:
                    upstream.settimeout(4)
                    try:
                        upstream.connect(sockaddr)
                    except OSError:
                        continue
                    self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    self.wfile.flush()
                    while True:
                        readable, _, _ = select.select([self.connection, upstream], [], [], 12)
                        if not readable:
                            return
                        for src in readable:
                            data = src.recv(65536)
                            if not data:
                                return
                            (upstream if src is self.connection else self.connection).sendall(data)
        except (OSError, UnicodeError):
            return


@contextmanager
def public_tunnel():
    class Proxy(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Proxy(("127.0.0.1", 0), PublicTunnel) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


def external_report(root, lychee):
    tracked = os.fsdecode(git(root, "ls-files", "-z")).split("\0")
    paths = [f"./{p}" for p in tracked if markdown(p) and safe_input(root, p)]
    urls = set()
    for start in range(0, len(paths), 100):
        result = lychee.run(root, paths[start:start + 100], "--dump", "--scheme", "https")
        if result.returncode:
            raise RuntimeError("Lychee could not extract links")
        urls.update(u for line in result.stdout.splitlines() if (u := public_url(line.strip())))
    report = Path(os.environ["GITHUB_STEP_SUMMARY"])
    with report.open("a") as summary:
        summary.write("## Public link advisory\n\n")
        summary.write(f"Found {len(urls)} allowlisted HTTPS URLs. Only the first 250 are checked.\n\n")
        if not urls:
            return
        input_file = lychee.temp / "public-urls.txt"
        input_file.write_text("\n".join(sorted(urls)[:250]) + "\n")
        with public_tunnel() as proxy:
            failures = lychee.failures(root, [str(input_file)], proxy=proxy)
        checked = set(sorted(urls)[:250])
        failed = sorted(checked & {url for _, url in failures})
        summary.write(f"{len(failed)} URLs need manual review (redirects are not followed).\n\n")
        summary.write("".join(f"- {url}\n" for url in failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["local", "external"])
    parser.add_argument("lychee", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        lychee = Lychee(str(args.lychee.resolve()), Path(temp))
        (local_check if args.mode == "local" else external_report)(Path.cwd(), lychee)


if __name__ == "__main__":
    main()
