#!/usr/bin/env python3
"""
sync_to_repo.py — put the current server code into the repository.

    # see what would move, change nothing (this is the default)
    python3 scripts/sync_to_repo.py --dry-run

    # Legacy server-only import, after reviewing the dry run. Writing needs
    # --apply; public payload publication is disabled.
    python3 scripts/sync_to_repo.py --repo ~/RIMS-Archival-Project- --apply

Manual copying is how the repository fell six weeks behind the server. This
copies what belongs in version control and nothing else, and it decides that by
an allow-list rather than by excluding things one at a time.

Why an allow-list
-----------------
A deny-list fails open. Forget one pattern and a manifest, a mailbox or a PII
vault is in a public repository forever, because git keeps history. An
allow-list fails closed: a new kind of file is not copied until someone decides
it should be. That asymmetry is the whole argument, and it is why this script
will refuse to copy a file type it has never seen rather than guess.

Every copy is also checked for content that should never leave, regardless of
which folder it came from. A file that cannot be checked (a symlink, something
that is not UTF-8 text, something unreadable or oversized) is blocked rather
than copied: the content check must never fail open.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

# What belongs in the repository, as (source glob, destination directory).
INCLUDE = [
    ("workbench/*.py", "src/workbench"),
    ("workbench/schema/*.py", "src/schema"),
    ("workbench/schema/rules/*.py", "src/schema/rules"),
    ("scripts/*.py", "scripts"),
    ("web/accession-workbench.html", "web"),
    ("intake/accession_registry.json", "intake"),
]

# Never copied, even from an included folder.
NEVER = re.compile(
    r"(^|/)(runs|data|demo|state|logs|_archive|review|public|__pycache__)/"
    r"|\.(parquet|jsonl|eml|mbox|pst|tgz|zip|log)$"
    r"|pii_map|prototype-data|review-data|workbench-data"
    r"|^intake/ACC-",
    re.I)

# Content that must not reach a public repository, checked per file.
LEAKS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "something shaped like an SSN"),
    (re.compile(r"(password|passwd|secret|api[_-]?key|token)[\"']?\s*[:=]\s*\S{6,}", re.I),
     "a credential"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\b(AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36,}"
                r"|github_pat_[A-Za-z0-9_]{22,}|sk-[A-Za-z0-9_-]{32,})"),
     "an access token"),
    (re.compile(r"/var/advanalytics/[\w/.-]*(uploads|datashare/[A-Z])", re.I),
     "an absolute share path"),
]


# Source and web files are small. Anything larger is data, not code.
MAX_BYTES = 2 * 1024 * 1024


def leaks_in_text(text: str) -> list[str]:
    found = []
    for pattern, label in LEAKS:
        m = pattern.search(text)
        if m:
            found.append(f"{label} at line {text[:m.start()].count(chr(10)) + 1}")
    return found


def read_checked(path: Path) -> tuple[bytes | None, list[str]]:
    """Read once and check exactly the bytes that would be written.

    Anything that cannot be checked is a problem, never a clean result.
    """
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            return None, [f"{size} bytes exceeds the {MAX_BYTES} byte limit"]
        data = path.read_bytes()
    except OSError as exc:
        return None, [f"unreadable ({exc.__class__.__name__}); not checked, not copied"]
    if len(data) > MAX_BYTES:
        return None, [f"{len(data)} bytes exceeds the {MAX_BYTES} byte limit"]
    try:
        if b"\0" in data:
            raise ValueError("NUL byte")
        text = data.decode("utf-8-sig")
    except ValueError:
        return None, ["binary or non-UTF-8 content cannot be checked"]
    return data, leaks_in_text(text)


def leaks_in(path: Path) -> list[str]:
    return read_checked(path)[1]


def has_symlink(path: Path, base: Path) -> bool:
    """True if `path` or any directory between it and `base` is a symlink."""
    probe = base
    for part in path.relative_to(base).parts:
        probe = probe / part
        if probe.is_symlink():
            return True
    return False


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(Path.home() / "RIMS-Archival-Project-"),
                    help="a clone of the repository")
    ap.add_argument("--dry-run", action="store_true",
                    help="report only; this is the default")
    ap.add_argument("--apply", action="store_true",
                    help="actually write into the repository clone")
    ap.add_argument("--public", action="store_true",
                    help="legacy flag; public payload publication remains disabled")
    ap.add_argument("--payload", default="demo/aw/prototype-data.json")
    ap.add_argument("--force", action="store_true",
                    help="refused; publication checks cannot be bypassed")
    ap.add_argument("--include-doc", action="append", default=[],
                    help="explicitly reviewed docs filename; repeat per file")
    args = ap.parse_args()
    if Path("state/deployed-code.json").exists() or Path("src/workbench").is_dir():
        print("Canonical checkout/deployment detected. Edit a GitHub task branch and use deploy_code.py; legacy reverse sync is disabled.", file=sys.stderr)
        return 2
    if args.force:
        print("--force cannot bypass publication checks", file=sys.stderr)
        return 2
    if args.apply and args.dry_run:
        print("--apply and --dry-run are mutually exclusive", file=sys.stderr)
        return 2
    dry_run = not args.apply
    includes = list(INCLUDE)
    for name in args.include_doc:
        # A literal name only: glob characters would select documents nobody
        # reviewed ("*.md" is every document).
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]*\.md", name):
            print("--include-doc requires a plain .md filename", file=sys.stderr)
            return 2
        includes.append(("docs/" + name, "docs"))

    repo = Path(args.repo)
    if not (repo / ".git").exists():
        print(f"{repo} is not a git clone.\n"
              f"  git clone https://github.com/terbe2022/RIMS-Archival-Project-.git "
              f"{repo}", file=sys.stderr)
        return 2

    copied, skipped, blocked, unchanged = [], [], [], []
    public_failed = False
    root = Path(".").resolve()
    repo_root = repo.resolve()
    if repo_root == root:
        print("The repository clone and the server working area must be separate "
              "directories.", file=sys.stderr)
        return 2
    pending = []
    seen = set()

    for pattern, dest_dir in includes:
        for src in sorted(Path(".").glob(pattern)):
            rel = src.as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            if NEVER.search(rel) or src.name.startswith("."):
                skipped.append(rel)
                continue
            # A copy would follow a link and publish whatever it points at
            # under an allow-listed name. The name says nothing about content.
            if has_symlink(root / src, root):
                blocked.append((rel, "symlink in the source path"))
                continue
            if not src.is_file():
                blocked.append((rel, "not a regular file"))
                continue
            data, problems = read_checked(src)
            if problems:
                blocked.append((rel, "; ".join(problems)))
                continue
            dest = repo_root / dest_dir / src.name
            if has_symlink(dest, repo_root):
                blocked.append((rel, "symlink in the destination path"))
                continue
            if dest.is_file() and digest_bytes(dest.read_bytes()) == digest_bytes(data):
                unchanged.append(rel)
                continue
            pending.append((dest, data))
            copied.append(f"{rel} -> {dest_dir}/{src.name}")

    # Nothing is written unless every file passed: a blocked file means the
    # working area needs a human look before any of it is staged.
    if not dry_run and not blocked:
        for dest, data in pending:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

    if args.public:
        print("Public payload publication is disabled. Use the authenticated backend.")

    print(f"\n{len(copied)} to copy, {len(unchanged)} unchanged, "
          f"{len(skipped)} excluded by rule, {len(blocked)} blocked on content")
    for c in copied:
        print(f"  + {c}")
    for rel, why in blocked:
        print(f"  ! {rel}: {why}")
    if blocked:
        print("\nBlocked files were NOT copied, and nothing else was written "
              "either. Look at each one — the check is "
              "crude and a false positive is possible, but a credential or an "
              "identifier in a public repository is permanent.")

    if dry_run:
        print("\ndry run — nothing written. Review the list, then repeat with --apply.")
        return 1 if blocked or public_failed else 0
    if copied and not blocked:
        print(f"\nNext:\n  cd {repo}\n  git status --short\n"
              f"  git diff\n"
              f"  git add <the reviewed files> && git commit -m 'Sync pipeline from the server'\n"
              f"  git push")
    return 1 if blocked or public_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
