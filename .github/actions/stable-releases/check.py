"""Detect newly introduced prereleases in version-controlled dependency inputs."""

import argparse
import json
from pathlib import PurePosixPath
import re
import subprocess
import sys
import tomllib

# A SemVer suffix after "-" denotes a prerelease; "+" alone is build metadata.
SEMVER_PRERELEASE = re.compile(
    r"v?\d+\.\d+\.\d+-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*(?:\+[0-9A-Za-z.-]+)?\Z",
    re.ASCII,
)
GO_PSEUDOVERSION = re.compile(
    r"v\d+\.\d+\.\d+-(?:[0-9A-Za-z.-]*0\.)?\d{14}-[a-f0-9]{12}(?:\+incompatible)?\Z"
)
PEP440_PRERELEASE = re.compile(
    r"v?(?:\d+!)?\d+(?:\.\d+)*(?:(?:[-_.]?(?:a|alpha|b|beta|rc|c|pre|preview)"
    r"[-_.]?\d*)(?=$|[-_.+])|(?:[-_.]?(?:post|rev|r)[-_.]?\d+|-\d+)?"
    r"[-_.]?dev[-_.]?\d*(?=$|\+))",
    re.IGNORECASE | re.ASCII,
)
NPM_GROUPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
TOOL_FILES = {
    ".terraform-version": "Terraform",
    ".node-version": "Node.js",
    ".python-version": "Python",
    ".go-version": "Go",
}


def npm_manifest(content):
    data = json.loads(content)
    for group in NPM_GROUPS:
        for name, value in data.get(group, {}).items():
            # Deliberately inspect explicit exact/range operands, not URLs or moving tags.
            if value.startswith("npm:") and "@" in value[4:]:
                name, value = value[4:].rsplit("@", 1)
            for operand in re.split(r"[\s|]+", value):
                version = operand.lstrip("^~<>=")
                if SEMVER_PRERELEASE.fullmatch(version):
                    yield name, version


def npm_lock(content):
    data = json.loads(content)
    if data["lockfileVersion"] not in (2, 3):
        raise ValueError("unsupported npm lockfile version")
    for path, entry in data["packages"].items():
        if "node_modules/" not in path or entry.get("link"):
            continue
        version = entry.get("version", "")
        if SEMVER_PRERELEASE.fullmatch(version):
            yield entry.get("name") or path.split("node_modules/")[-1], version


def pnpm_lock(content):
    # Use Psych's safe loader, already available on the Ubuntu CI runner.
    # This understands quoted keys and YAML syntax without loading custom types.
    script = "puts JSON.generate(YAML.safe_load(STDIN.read, aliases: false))"
    output = subprocess.run(
        ["ruby", "-rjson", "-ryaml", "-e", script],
        input=content, text=True, capture_output=True, check=False,
    )
    if output.returncode:
        raise ValueError("invalid pnpm YAML")
    data = json.loads(output.stdout)
    if str(data["lockfileVersion"]) != "9.0":
        raise ValueError("unsupported pnpm lockfile version")
    for package in data.get("packages", {}):
        # v9 stores peer variants under snapshots, not the package inventory.
        name, at, version = package.rpartition("@")
        if at and name and SEMVER_PRERELEASE.fullmatch(version):
            yield name, version


def uv_lock(content):
    data = tomllib.loads(content)
    if data["version"] != 1:
        raise ValueError("unsupported uv lockfile version")
    for package in data.get("package", []):
        version = package.get("version", "")
        if PEP440_PRERELEASE.match(version):
            name = re.sub(r"[-_.]+", "-", package["name"]).lower()
            yield name, version


def go_mod(content):
    # go.mod's comment, directives and block syntax: scan only actual module
    # selections and replacements, plus explicitly pinned Go toolchains.
    directive = ""
    for line in content.splitlines():
        # Module paths cannot contain whitespace. Quoted paths can contain //.
        tokens = re.findall(r'"[^"\n]*"|[^\s"]+', line.strip())
        if not tokens or tokens[0].startswith("//"):
            continue
        for index, token in enumerate(tokens):
            if token.startswith("//"):
                tokens = tokens[:index]
                break
        if not tokens:
            continue
        if tokens == [")"]:
            directive = ""
            continue
        if tokens[0] in {"require", "replace"}:
            command, *args = tokens
            if args == ["("]:
                directive = command
                continue
        elif directive:
            command, args = directive, tokens
        elif tokens[0] in {"go", "toolchain"} and len(tokens) == 2:
            version = tokens[1]
            if re.fullmatch(r"(?:go)?\d+\.\d+(?:\.\d+)?(?:rc|beta)\d+", version):
                yield "Go", version.removeprefix("go")
            continue
        else:
            continue
        if command == "replace" and "=>" in args:
            args = args[args.index("=>") + 1 :]
        if len(args) == 2:
            name, version = args
            if SEMVER_PRERELEASE.fullmatch(version) and not GO_PSEUDOVERSION.fullmatch(version):
                yield name.strip('"'), version


PARSERS = {
    "package.json": npm_manifest,
    "package-lock.json": npm_lock,
    "npm-shrinkwrap.json": npm_lock,
    "pnpm-lock.yaml": pnpm_lock,
    "uv.lock": uv_lock,
    "go.mod": go_mod,
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def collect(repo, commit):
    findings = set()
    for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, _, oid = metadata.split()
        path = raw_path.decode("utf-8", errors="surrogateescape")
        name = PurePosixPath(path).name
        if name not in PARSERS and name not in TOOL_FILES:
            continue
        if mode not in {b"100644", b"100755"}:
            raise ValueError(f"{path!r}: dependency input is not a regular file")
        blob = oid.decode("ascii")
        try:
            if int(git(repo, "cat-file", "-s", blob)) > 32 * 1024 * 1024:
                raise ValueError("dependency input exceeds 32 MiB")
            content = git(repo, "cat-file", "blob", blob).decode("utf-8")
            if name in PARSERS:
                versions = PARSERS[name](content)
            else:
                version = content.strip()
                matcher = PEP440_PRERELEASE.match if name == ".python-version" else SEMVER_PRERELEASE.fullmatch
                if name == ".go-version" and re.fullmatch(r"(?:go)?\d+\.\d+(?:\.\d+)?(?:rc|beta)\d+", version):
                    versions = [(TOOL_FILES[name], version)]
                else:
                    versions = [(TOOL_FILES[name], version)] if matcher(version) else []
            findings.update((path, dependency, version) for dependency, version in versions)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{path!r}: invalid or unsupported dependency input") from error
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", required=True, help="Full baseline commit SHA")
    parser.add_argument("--candidate", required=True, help="Full candidate commit SHA")
    args = parser.parse_args()
    for commit in (args.base, args.candidate):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit):
            parser.error("base and candidate must be full hexadecimal commit SHAs")
    try:
        base = collect(args.repo, args.base)
        candidate = collect(args.repo, args.candidate)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Could not validate stable releases: {error}", file=sys.stderr)
        return 2
    new = candidate - base
    for path, name, version in sorted(new):
        print(f"New prerelease: {name!a} {version!a} in {path!a}")
    print(f"New prereleases: {len(new)}; unchanged: {len(candidate & base)}")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
