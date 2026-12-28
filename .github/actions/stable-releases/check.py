"""Detect newly introduced prereleases in version-controlled dependency inputs."""

import argparse
from collections import Counter
import json
import os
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
SEMVER_BETA = re.compile(
    r"v?\d+\.\d+\.\d+-beta(?:[.-]?\d+)?(?:\+[0-9A-Za-z.-]+)?\Z",
    re.IGNORECASE | re.ASCII,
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
PEP440_BETA = re.compile(
    r"v?(?:\d+!)?\d+(?:\.\d+)*[-_.]?(?:b|beta)[-_.]?\d*(?:\+[0-9A-Za-z.-]+)?\Z",
    re.IGNORECASE | re.ASCII,
)
NPM_NONSTABLE_TAG = re.compile(
    r"(?:alpha|beta|canary|dev|edge|experimental|insiders?|nightly|next|preview|rc|snapshot)"
    r"(?:[-.][0-9A-Za-z.-]+)?\Z",
    re.IGNORECASE | re.ASCII,
)
PYTHON_REQUIREMENT = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*\(?(.*)$",
    re.ASCII,
)
NPM_GROUPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
TOOL_FILES = {
    ".terraform-version": "Terraform",
    ".node-version": "Node.js",
    ".python-version": "Python",
    ".go-version": "Go",
}


# Exact one-time migration allowance for Snakey, copied from the Tools lockfile
# at bb71b3c2a92227075396b3fcdc99ab71694c2bdc. Remove after upgrading.
GAMES_MIGRATION = Counter({
    ("package.json", "prisma", "8.0.0-rc.36"): 1,
    ("package-lock.json", "prisma", "8.0.0-rc.36"): 1,
    ("package-lock.json", "@alchemy.run/sigil", "0.1.0-alpha.4"): 1,
    **{("package-lock.json", "@distilled.cloud/" + name, "1.0.0-rc.20"): 1
       for name in ("aws", "aws4signer", "core", "prisma", "s3")},
    **{("package-lock.json", "@prisma/" + name, "8.0.0-rc.25"): 1
       for name in ("orm-family-sql", "orm-framework", "orm-postgres", "orm-target-postgres", "orm-toolchain")},
    ("package-lock.json", "clipanion", "4.0.0-rc.4"): 1,
})


def npm_manifest(content):
    data = json.loads(content)
    for group in NPM_GROUPS:
        for name, value in data.get(group, {}).items():
            # Deliberately inspect explicit exact/range operands, not URLs or moving tags.
            if value.startswith("npm:") and "@" in value[4:]:
                name, value = value[4:].rsplit("@", 1)
            if NPM_NONSTABLE_TAG.fullmatch(value):
                yield name, value
            for operand in re.split(r"[\s|]+", value):
                if operand.startswith("<") and not operand.startswith("<="):
                    continue
                version = operand.lstrip("^~<>=")
                if SEMVER_PRERELEASE.fullmatch(version):
                    yield name, version


def npm_lock_records(content):
    data = json.loads(content)
    if data["lockfileVersion"] not in (2, 3):
        raise ValueError("unsupported npm lockfile version")
    packages = data["packages"]
    direct_paths = set()
    # npm hoists transitive modules. Resolve direct edges from each project
    # importer instead of assuming root node_modules entries are all direct.
    for scope, importer in packages.items():
        path = PurePosixPath(scope)
        if "node_modules" in path.parts:
            continue
        for group in NPM_GROUPS:
            for name in importer.get(group, {}):
                for parent in (path, *path.parents):
                    candidate = (parent / "node_modules" / name).as_posix()
                    if candidate in packages:
                        direct_paths.add(candidate)
                        break
    for path, entry in packages.items():
        if "node_modules/" not in path or entry.get("link"):
            continue
        version = entry.get("version", "")
        if SEMVER_PRERELEASE.fullmatch(version):
            name = entry.get("name") or path.split("node_modules/")[-1]
            yield name, version, "" in packages and path not in direct_paths


def npm_lock(content):
    for name, version, _ in npm_lock_records(content):
        yield name, version


def pnpm_lock_data(content):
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
    return data


def pnpm_package_prereleases(data):
    for package in data.get("packages", {}):
        # v9 stores peer variants under snapshots, not the package inventory.
        name, at, version = package.rpartition("@")
        if at and name and SEMVER_PRERELEASE.fullmatch(version):
            yield name, version


def pnpm_lock(content):
    yield from pnpm_package_prereleases(pnpm_lock_data(content))


def pnpm_direct_selections(data):
    # Every workspace importer can introduce a direct dependency, including an
    # npm alias whose installed package name differs from the manifest key.
    importers = data["importers"]
    if not isinstance(importers, dict) or not importers:
        raise ValueError("pnpm importers are missing or invalid")
    selections = set()
    for importer in importers.values():
        for group in NPM_GROUPS:
            for name, entry in importer.get(group, {}).items():
                specifier, version = entry["specifier"], entry["version"]
                if not isinstance(specifier, str) or not isinstance(version, str):
                    raise ValueError("invalid pnpm direct dependency")
                resolved = version.split("(", 1)[0].removeprefix("npm:")
                target, at, selected = resolved.rpartition("@")
                if at and target:
                    name, resolved = target, selected
                if specifier.startswith("npm:"):
                    target, at, _ = specifier[4:].rpartition("@")
                    if at and target:
                        name = target
                selections.add((name, resolved))
    return selections


def python_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def uv_lock_records(content):
    data = tomllib.loads(content)
    if data["version"] != 1:
        raise ValueError("unsupported uv lockfile version")
    packages = data.get("package", [])
    local = [
        package for package in packages
        if {"editable", "virtual"} & package.get("source", {}).keys()
    ]
    root_known = any(
        "." in (package["source"].get("editable"), package["source"].get("virtual"))
        for package in local
    )
    direct_names = {python_name(package["name"]) for package in local}
    for package in local:
        dependency_sets = [package.get("dependencies", [])]
        for group in ("optional-dependencies", "dev-dependencies"):
            dependency_sets.extend(package.get(group, {}).values())
        for dependencies in dependency_sets:
            direct_names.update(python_name(edge["name"]) for edge in dependencies)
    # The supported project locks declare a local root. Do not infer indirect
    # status for scripts or alternate manifests whose direct edges lie elsewhere.
    can_classify = root_known and not data.get("manifest")
    for package in packages:
        version = package.get("version", "")
        if PEP440_PRERELEASE.match(version):
            name = python_name(package["name"])
            yield name, version, can_classify and name not in direct_names


def uv_lock(content):
    for name, version, _ in uv_lock_records(content):
        yield name, version


def python_requirements(requirements):
    for requirement in requirements:
        # Exact selectors only; a ceiling like <3.0.0a0 deliberately excludes
        # prereleases rather than selecting them. Ignore unversioned URLs/paths.
        match = PYTHON_REQUIREMENT.match(requirement)
        if not match:
            continue
        name, constraints = match.groups()
        constraints = re.split(r"[;#)]|\s+--", constraints, maxsplit=1)[0].strip()
        for constraint in constraints.split(","):
            exact = re.fullmatch(r"\s*={2,3}\s*(\S+)\s*", constraint)
            if exact and PEP440_PRERELEASE.match(exact[1]):
                yield python_name(name), exact[1]


def requirements_txt(content):
    yield from python_requirements(content.replace("\\\n", "").splitlines())


def pyproject(content):
    data = tomllib.loads(content)
    project = data.get("project", {})
    yield from python_requirements(project.get("dependencies", []))
    for requirements in project.get("optional-dependencies", {}).values():
        yield from python_requirements(requirements)
    for requirements in data.get("dependency-groups", {}).values():
        yield from python_requirements(item for item in requirements if isinstance(item, str))


def terraform_lock(content):
    # Terraform emits a generated provider block with a quoted address and one
    # quoted version. Constraints and hashes are not selected versions.
    provider = None
    version = None
    for line in content.splitlines():
        if provider is None:
            start = re.fullmatch(r'\s*provider\s+"([^"]+)"\s*\{\s*(?:#.*)?', line)
            if start:
                provider = start[1]
                version = None
            elif line.split("#", 1)[0].strip():
                raise ValueError("unexpected Terraform lockfile content")
        elif re.fullmatch(r"\s*}\s*(?:#.*)?", line):
            if version is None:
                raise ValueError("Terraform provider has no version")
            if SEMVER_PRERELEASE.fullmatch(version):
                yield provider, version
            provider = None
        else:
            field = re.fullmatch(r'\s*version\s*=\s*"([^"]+)"\s*(?:#.*)?', line)
            if field:
                if version is not None:
                    raise ValueError("Terraform provider has repeated version")
                version = field[1]
    if provider is not None:
        raise ValueError("Terraform provider block is not closed")


def go_mod_records(content, *, include_pseudoversions=False):
    # go.mod's comment, directives and block syntax: scan only actual module
    # selections and replacements, plus explicitly pinned Go toolchains.
    directive = ""
    for line in content.splitlines():
        # Module paths cannot contain whitespace. Quoted paths can contain //.
        tokens = re.findall(r'"[^"\n]*"|[^\s"]+', line.strip())
        if not tokens or tokens[0].startswith("//"):
            continue
        indirect = False
        for index, token in enumerate(tokens):
            if token.startswith("//"):
                indirect = ["//", "indirect"] == tokens[index:]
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
                yield "Go", version.removeprefix("go"), False
            continue
        else:
            continue
        if command == "replace" and "=>" in args:
            args = args[args.index("=>") + 1 :]
        if len(args) == 2:
            name, version = args
            if not SEMVER_PRERELEASE.fullmatch(version):
                continue
            if include_pseudoversions or not GO_PSEUDOVERSION.fullmatch(version):
                yield name.strip('"'), version, command == "require" and indirect



def go_mod(content, *, include_pseudoversions=False):
    for name, version, _ in go_mod_records(content, include_pseudoversions=include_pseudoversions):
        yield name, version


PARSERS = {
    "package.json": npm_manifest,
    "package-lock.json": npm_lock,
    "npm-shrinkwrap.json": npm_lock,
    "pnpm-lock.yaml": pnpm_lock,
    "uv.lock": uv_lock,
    "go.mod": go_mod,
    ".terraform.lock.hcl": terraform_lock,
    "pyproject.toml": pyproject,
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def collect(repo, commit):
    findings = Counter()
    pseudoversions = Counter()
    transitive_betas = Counter()
    for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, _, oid = metadata.split()
        path = raw_path.decode("utf-8", errors="surrogateescape")
        name = PurePosixPath(path).name
        requirement_file = re.fullmatch(r"(?:requirements(?:[-_.][A-Za-z0-9._-]+)?\.txt|[^/]+\.txt)", name) and (
            name.startswith("requirements") or "requirements" in PurePosixPath(path).parts[:-1]
        )
        if name not in PARSERS and name not in TOOL_FILES and not requirement_file:
            continue
        if mode not in {b"100644", b"100755"}:
            raise ValueError(f"{path!r}: dependency input is not a regular file")
        blob = oid.decode("ascii")
        try:
            if int(git(repo, "cat-file", "-s", blob)) > 32 * 1024 * 1024:
                raise ValueError("dependency input exceeds 32 MiB")
            content = git(repo, "cat-file", "blob", blob).decode("utf-8")
            if name == "pnpm-lock.yaml":
                data = pnpm_lock_data(content)
                direct = pnpm_direct_selections(data) if data.get("importers") else None
                records = (
                    (dependency, version, direct is not None and (dependency, version) not in direct)
                    for dependency, version in pnpm_package_prereleases(data)
                )
            elif name in {"package-lock.json", "npm-shrinkwrap.json"}:
                records = npm_lock_records(content)
            elif name == "uv.lock":
                records = uv_lock_records(content)
            elif name == "go.mod":
                records = go_mod_records(content, include_pseudoversions=True)
            elif requirement_file:
                records = ((dependency, version, False) for dependency, version in requirements_txt(content))
            elif name in PARSERS:
                records = ((dependency, version, False) for dependency, version in PARSERS[name](content))
            else:
                version = content.strip()
                matcher = PEP440_PRERELEASE.match if name == ".python-version" else SEMVER_PRERELEASE.fullmatch
                if name == ".go-version" and re.fullmatch(r"(?:go)?\d+\.\d+(?:\.\d+)?(?:rc|beta)\d+", version):
                    records = [(TOOL_FILES[name], version, False)]
                else:
                    records = [(TOOL_FILES[name], version, False)] if matcher(version) else []
            beta = PEP440_BETA if name == "uv.lock" else SEMVER_BETA
            for dependency, version, transitive in records:
                key = (path, dependency, version)
                if name == "go.mod" and GO_PSEUDOVERSION.fullmatch(version):
                    pseudoversions[key] += 1
                elif transitive and beta.fullmatch(version):
                    transitive_betas[key] += 1
                else:
                    findings[key] += 1
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{path!r}: invalid or unsupported dependency input") from error
    return findings, pseudoversions, transitive_betas


def games_migration_allowance(repository, base_sha):
    if repository.lower() == "jae-labs/games" and base_sha == "aef62b0615bdc5a10fd7dd00a10ed715aeb72e15":
        return GAMES_MIGRATION
    return Counter()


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
        base, base_pseudo, base_betas = collect(args.repo, args.base)
        candidate, candidate_pseudo, candidate_betas = collect(args.repo, args.candidate)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Could not validate stable releases: {error}", file=sys.stderr)
        return 2
    new = candidate - base
    allowance = games_migration_allowance(os.environ.get("GITHUB_REPOSITORY", ""), args.base)
    allowed = new & allowance
    for (path, name, version), occurrences in sorted(allowed.items()):
        print(f"Allowed Games migration: {name!a} {version!a} in {path!a} ({occurrences})")
    new -= allowed
    for (path, name, version), occurrences in sorted(new.items()):
        print(f"New prerelease: {name!a} {version!a} in {path!a} ({occurrences} new)")
    print(f"New prereleases: {new.total()}; unchanged: {(candidate & base).total()}")
    print(
        f"Go untagged pseudoversions (not blocked): {candidate_pseudo.total()}; "
        f"new: {(candidate_pseudo - base_pseudo).total()}"
    )
    for (path, name, version), occurrences in sorted((candidate_betas - base_betas).items()):
        print(f"New transitive beta (not blocked): {name!a} {version!a} in {path!a} ({occurrences} new)")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
