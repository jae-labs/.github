"""Plan CI from tracked names only. Never import or execute the candidate checkout."""
import json
import os
import re
import subprocess


def changed_files(event, base):
    if event != "pull_request":
        return []
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("Invalid pull request base")
    raw = subprocess.check_output([
        "git", "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD", "--",
    ])
    return [os.fsdecode(p) for p in raw.split(b"\0") if p]


def is_doc(path):
    return path.lower().endswith((".md", ".markdown")) and not path.startswith(
        ("src/", "public/", "static/", "content/", "tests/", "fixtures/")
    )


def classify(files, modules, languages, check_docs=False):
    for entries in (modules, languages):
        if not isinstance(entries, list) or not all(
            isinstance(item, str) and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", item)
            for item in entries
        ) or len(entries) != len(set(entries)):
            raise ValueError("Invalid matrix inputs")
    full = not files or ".github/workflows/ci.yml" in files
    paths = [p for p in files if not is_doc(p)]
    code = [p for p in paths if not p.startswith(".github/") and p not in {
        "CODEOWNERS", "LICENSE", ".markdownlint-cli2.yaml", "lefthook.yml", "codecov.yml",
    }]

    def matches(pattern):
        return full or any(re.search(pattern, p) for p in paths)

    python = matches(r"(\.pyi?$|(^|/)(pyproject\.toml|uv\.lock|\.python-version|requirements[^/]*\.txt)$)")
    js = matches(r"(\.(?:[cm]?[jt]sx?|astro|vue|svelte)$|(^|/)(package(?:-lock)?\.json|pnpm-lock\.yaml|\.nvmrc)$)")
    actions = matches(r"^\.github/(workflows|actions)/|(^|/)action\.ya?ml$")
    scopes = {
        "actions": actions, "javascript": js, "javascript-typescript": js,
        "python": python, "go": matches(r"(\.go$|(^|/)go\.(mod|sum|work)$)"),
        "ruby": matches(r"(\.rb$|(^|/)Gemfile(\.lock)?$)"),
    }
    active = [lang for lang in languages if scopes.get(lang, True)]
    dependencies = actions or matches(
        r"(^|/)(requirements/|requirements[^/]*\.txt$|go\.(mod|sum|work)$|Gemfile|Dockerfile|"
        r"\.nvmrc$|\.\w+-version$|[^/]*\.(json|lock|toml|ya?ml|hcl|tf|rb)$|Makefile$)"
    )
    shared_tf = matches(r"^(\.terraform-version|\.tflint\.hcl|Makefile|scripts/.*)$")
    roots = [m for m in modules if shared_tf or any(p.startswith(m + "/") for p in code)]
    if modules:
        for path in code:
            if path.endswith((".tf", ".tf.json")) and path.split("/")[0] not in modules:
                raise ValueError("Terraform root missing from the validation matrix")

    frontend = scraper = tenant = migrations = browser = full
    for p in code:
        if p.startswith(("supabase/migrations/", "supabase/tests/migration-upgrade/")) or p == "scripts/test-migration-upgrade.mjs":
            migrations = True
            tenant |= p.startswith("supabase/migrations/")
        elif p.startswith(("supabase/", "scripts/test-database.", "scripts/test-account-deletion.", "scripts/test-crawl-concurrency.")):
            tenant = True
        elif p.startswith("services/scraper/"):
            scraper = tenant = True
        elif p.startswith("tests/browser/"):
            browser = True
        elif p.startswith(("public/", "packages/ui/", "src/")) or p == "index.html":
            frontend = browser = True
            tenant |= p.startswith("src/") and not p.endswith((".css", ".svg", ".png"))
        elif p.startswith("scripts/"):
            frontend = tenant = browser = True
        elif p.startswith(("vite.config.", "tsconfig", ".oxlint")):
            frontend = browser = True
        elif p in {"package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", ".nvmrc"}:
            frontend = tenant = browser = True
        elif p == ".gitignore":
            continue
        else:
            frontend = scraper = tenant = browser = True

    return {
        "code": full or check_docs or bool(code),
        "integration": full or any(not p.startswith("tests/") for p in code),
        "browser": full or any(not (p.endswith((".test.ts", ".test.js", ".test.mjs", ".test.tsx"))
                                      or p.startswith(("tests/unit/", "vitest.config."))) for p in code),
        "docs": full or any(is_doc(p) for p in files),
        "frontend": frontend, "scraper": scraper, "tenant": tenant,
        "migrations": migrations, "app_browser": browser,
        "worker": matches(r"^(cloudflare/worker\.js|tests/worker.*|\.nvmrc|Makefile|scripts/.*)$"),
        "tf": shared_tf or bool(roots) or matches(r"\.(tf|tfvars|tfvars\.json|hcl)$"),
        "modules": roots, "run_validate": bool(roots),
        "workflow_audit": actions, "codeql_languages": active, "run_codeql": bool(active),
        "python": python, "dependencies": dependencies,
    }


if __name__ == "__main__":
    env = os.environ
    result = classify(changed_files(env["EVENT_NAME"], env["BASE_SHA"]),
                      json.loads(env["ALL_MODULES"]), json.loads(env["CODEQL_LANGUAGES"]),
                      env["RUN_CHECKS_ON_DOCS"] == "true")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for key, value in result.items():
            print(f"{key}={json.dumps(value)}", file=output)
