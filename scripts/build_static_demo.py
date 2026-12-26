"""Build the static web demo (GitHub Pages) from finished pipeline runs.

    python scripts/build_static_demo.py --out site \
        --run "synthetic-desktop-001=runs/demo/synthetic-desktop-001" \
        --run "public-domain-images-004=runs/demo/public-domain-images-004"

scripts/rebuild_demo_runs.sh makes the four published runs and then calls this.

Each run is served once by the real review server in this process. Every API answer the app
needs is saved as a file under site/static-api/, and the app is copied in with static-demo.js,
which answers the app's requests from those files. The result is plain files, with no server.

Only runs over the repository's test collections are accepted: synthetic accessions and the
public-domain image set under validation/synthetic-accessions/. The original files are copied
into the site for preview, so nothing private may ever be built into it.

The build stops rather than publish something wrong:
  * each file list is read page by page until the distinct identifiers equal the total the
    server reports;
  * an original is copied only when the server says a preview is available, and the list and
    the file detail must agree about it;
  * bundle.zip holds only the listed members of the original run (triage.csv, ranked.csv,
    folders.csv, pii_locations.csv, run.json, REPORT.md, semantic_layer.jsonl,
    decisions_export.csv and redacted/), requested without a reviewer name and with machine
    paths rewritten; job.json, intake.json, brief.json and decisions.jsonl are left out.
    export.csv is not saved, because the page writes it from the reviewer's own saves;
  * the build fails if any JSON file or text member holds an absolute path (POSIX, drive
    letter, UNC or file://) that is not text of the test collection itself, a filled-in
    reviewer field, or a member that is neither UTF-8 text nor a known image or PDF type;
  * the site is built in a staging folder and moved into place only when every check has
    passed, so a failed build leaves nothing behind.

Each file in files.json also carries its answer-key entry where the run has one, so the page
can score a visitor's own reviews as the server does.

Check the result in a browser with scripts/check_static_demo.cjs.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "src"))
import review_server  # noqa: E402

ALLOWED_ROOT = (REPO / "validation" / "synthetic-accessions").resolve()
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def check_run(src: Path) -> None:
    meta = json.loads((src / "run.json").read_text(encoding="utf-8"))
    root = Path(meta.get("root") or "")
    root = (root if root.is_absolute() else REPO / root).resolve()
    if root != ALLOWED_ROOT and ALLOWED_ROOT not in root.parents:
        raise SystemExit(f"{src}: its files are not a repository test collection ({root}); refusing to publish it")


def get(base: str, path: str):
    try:
        with urllib.request.urlopen(base + path, timeout=120) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), ""


PAGE = 2000     # the server's largest page


def list_all(base: str, path: str) -> list[dict]:
    """Every row of a file list, page by page. One request returns at most PAGE rows, so a
    collection larger than that was silently cut short (demo review 2026-12-17, finding 14).
    Stops the build unless the distinct identifiers add up to the total the server reports."""
    sep = "&" if "?" in path else "?"
    items, seen, total, off = [], set(), None, 0
    while total is None or off < total:
        code, body, _ = get(base, f"{path}{sep}limit={PAGE}&offset={off}")
        if code != 200:
            raise SystemExit(f"{path}: HTTP {code} at offset {off}")
        page = json.loads(body)
        if total is None:
            total = page["total"]
        elif page["total"] != total:
            raise SystemExit(f"{path}: total changed from {total} to {page['total']} while paging")
        if not page["items"] and total == 0:
            break                                   # a run with no files is not an error
        if not page["items"]:
            raise SystemExit(f"{path}: empty page at offset {off} of {total}")
        for it in page["items"]:
            if it["file_uid"] in seen:
                raise SystemExit(f"{path}: {it['file_uid']} listed twice")
            seen.add(it["file_uid"])
        items += page["items"]
        off += len(page["items"])
    if len(seen) != total:
        raise SystemExit(f"{path}: {len(seen)} distinct files listed, {total} reported")
    return items


def _spellings(p: Path) -> list[str]:
    """A path as it can appear in text: as is, with forward slashes, and JSON-escaped."""
    raw = str(p)
    out = {raw, raw.replace("\\", "/"), raw.replace("\\", "\\\\"), raw.replace("/", "\\"), raw.replace("/", "\\\\")}
    return sorted(out, key=len, reverse=True)


class Scrubber:
    """Takes machine paths out of text bound for the public site and checks none is left.
    The run's root becomes its folder name; other paths lose the checkout prefix."""

    def __init__(self, roots: list[Path], private: list[Path]):
        self.swap = []
        for r in roots:
            self.swap += [(s, r.name) for s in _spellings(r)]
        for p in private:
            for s in _spellings(p):
                self.swap += [(s + sep, "") for sep in ("/", "\\\\", "\\")] + [(s, "")]
        self.swap.sort(key=lambda kv: len(kv[0]), reverse=True)
        self.forbidden = sorted({s for r in roots + private for s in _spellings(r) if len(s) > 3})

    def text(self, t: str) -> str:
        for a, b in self.swap:
            t = t.replace(a, b)
        return t

    def data(self, body: bytes) -> bytes:
        try:
            return self.text(body.decode("utf-8")).encode("utf-8")
        except UnicodeDecodeError:
            # Not UTF-8: replace byte for byte (Latin-1 maps every byte to itself), so a
            # path in such a member is still removed. verify() decides whether it may stay.
            return self.text(body.decode("latin-1")).encode("latin-1", "replace")

    def leaks(self, body: bytes) -> list[str]:
        """Known machine paths of this build, in text or in bytes (UTF-8 and UTF-16)."""
        try:
            t = body.decode("utf-8")
            return [f for f in self.forbidden if f in t]
        except UnicodeDecodeError:
            return [f for f in self.forbidden
                    if f.encode("utf-8") in body or f.encode("utf-16-le") in body]


# What the public download may hold. Everything else a run folder has stays out: job.json and
# intake.json carry the submitter's id, archivists' names and the source location, and
# decisions.jsonl carries reviewers' work (security review 2026-12-26, finding 2).
BUNDLE_MEMBERS = {"triage.csv", "ranked.csv", "folders.csv", "pii_locations.csv", "run.json", "REPORT.md",
                  "semantic_layer.jsonl", "decisions_export.csv"}
BUNDLE_DIRS = ("redacted/",)
# Members that may be binary. Everything else must be UTF-8 text or the build stops.
BINARY_EXT = {".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".bmp", ".webp", ".pdf"}


def bundle_member_allowed(name: str) -> bool:
    return name in BUNDLE_MEMBERS or (name.startswith(BUNDLE_DIRS) and ".." not in name.split("/"))


def clean_bundle(body: bytes, scrub: Scrubber, root_name: str) -> bytes:
    """The run's download: only the members the demo offers, with no machine path in any
    of them (finding 02)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.is_dir() or not bundle_member_allowed(info.filename):
                continue
            data = scrub.data(zin.read(info.filename))
            if info.filename == "run.json":
                meta = json.loads(data)
                meta["root"] = root_name
                data = json.dumps(meta, indent=2).encode("utf-8")
            zout.writestr(info.filename, data)
    return out.getvalue()


# An absolute location on some machine, whichever machine: a POSIX path of two or more
# segments, a drive letter, a UNC share or a file:// URL. Relative paths inside a collection
# ("Research/data/raw/x.csv") and web addresses ("https://...") are not matched.
_ABS_PATH = re.compile(
    r"""(?:^|(?<=[\s"'`=(\[{<>,;|]))/(?!/)[A-Za-z_.][\w.\-]*/[\w.\-]+[^\s"'<>|,;)\]]*   # /home/x/...
      | (?<![A-Za-z0-9])[A-Za-z]:[\\/](?![\\/])[\w.\-$][^\s"'<>|,;)\]]*           # C:\x  C:/x
      | (?<![\w\\])\\\\[\w.\-]+\\[\w.\-$]+[^\s"'<>|,;)\]]*                        # \\server\share
      | file:/{1,3}[^\s"'<>|,;)\]]*                                               # file:///x
    """, re.X)
_OWN_URLS = ("/api/", "/static-api/")       # the app's own addresses
# Keys whose value names a person using the system. Published JSON must not carry one.
_ALIAS_KEYS = {"reviewer", "submitted_by", "created_by", "requested_by", "uploaded_by", "username", "netid"}
_ALIAS_COLS = {"reviewer", "submitted_by"}


class Corpus:
    """The test collections being published. A path-like string that stands word for word
    in one of their files is the collection's own text (a config file that names
    S:\\Collections, say), not a machine path, and may be shown."""

    def __init__(self, roots: list[Path]):
        self.roots, self._blobs, self._rels, self._seen = roots, None, None, {}

    def has(self, token: str) -> bool:
        if token not in self._seen:
            if self._blobs is None:
                files = [(r, f) for r in self.roots if r.is_dir() for f in sorted(r.rglob("*")) if f.is_file()]
                self._blobs = [f.read_bytes().lower() for _, f in files]
                self._rels = ["/" + f.relative_to(r).as_posix().lower() for r, f in files]
            t = token.lower()
            needles = [t.encode("utf-8"), t.encode("utf-16-le")]
            # the tail of a file's own relative path ("New Folder /stuff/keep/x.csv") is a
            # location inside the collection
            self._seen[token] = (any(t.replace("\\", "/") in rel for rel in self._rels)
                                 or any(n in b for b in self._blobs for n in needles))
        return self._seen[token]


def _strings(name: str, text: str):
    """The text values of a member: JSON is parsed, so escapes do not hide or fake a path."""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield str(k)
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
        elif isinstance(o, str):
            yield o
    low = name.lower()
    try:
        if low.endswith(".json"):
            yield from walk(json.loads(text))
            return
        if low.endswith(".jsonl"):
            docs = [json.loads(line) for line in text.splitlines() if line.strip()]
            for d in docs:
                yield from walk(d)
            return
    except json.JSONDecodeError:
        pass
    yield text


def _aliases(name: str, text: str) -> list[str]:
    found = []
    low = name.lower()
    if low.endswith((".json", ".jsonl")):
        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k in _ALIAS_KEYS and isinstance(v, str) and v.strip():
                        found.append(f"{k} is filled in")
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        try:
            for doc in ([json.loads(text)] if low.endswith(".json") else
                        [json.loads(line) for line in text.splitlines() if line.strip()]):
                walk(doc)
        except json.JSONDecodeError:
            pass
    elif low.endswith(".csv"):
        import csv
        rows = csv.DictReader(io.StringIO(text))
        for col in _ALIAS_COLS & set(rows.fieldnames or []):
            if any((r.get(col) or "").strip() for r in rows):
                found.append(f"column {col} is filled in")
                break
    return sorted(set(found))


def member_problems(name: str, body: bytes, scrub: Scrubber, corpus: Corpus | None = None, original: bool = False) -> list[str]:
    """Why a file must not be published, or []. `original` marks a file of the test
    collection copied as it is for preview: it is the collection, so only this build's own
    paths are looked for in it."""
    bad = list(scrub.leaks(body))
    if original:
        return bad
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        if Path(name).suffix.lower() in BINARY_EXT:
            return bad
        return bad + ["not UTF-8 text and not an allowed binary type, so it cannot be checked"]
    for s in _strings(name, text):
        for m in _ABS_PATH.finditer(s):
            tok = m.group(0).rstrip(".:")
            if tok.startswith(_OWN_URLS) or (corpus is not None and corpus.has(tok)):
                continue
            bad.append("absolute path " + (tok if len(tok) <= 60 else tok[:60] + "…"))
    return sorted(set(bad + _aliases(name, text)))


def verify(api: Path, scrub: Scrubber, corpus: Corpus | None = None) -> None:
    """Stop the build if anything under static-api could carry a machine path, a person's
    account name or a file that cannot be checked. Every file is looked at; a kind of file
    this function does not know stops the build."""
    bad = []
    for f in sorted(api.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(api).as_posix()
        if f.suffix == ".json":
            bad += [f"{rel}: {x}" for x in member_problems(f.name, f.read_bytes(), scrub, corpus)]
        elif f.suffix == ".zip":
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if not bundle_member_allowed(n):
                        bad.append(f"{rel}!{n}: not a member the public download may hold")
                        continue
                    bad += [f"{rel}!{n}: {x}" for x in member_problems(n, z.read(n), scrub, corpus)]
        elif f.name == "content":
            bad += [f"{rel}: {x}" for x in member_problems(f.name, f.read_bytes(), scrub, corpus, original=True)]
        elif f.name == "redacted":
            bad += [f"{rel}: {x}" for x in member_problems("redacted.txt", f.read_bytes(), scrub, corpus)]
        else:
            bad.append(f"{rel}: a kind of file the leak check does not know")
    if bad:
        raise SystemExit("not safe to publish:\n  " + "\n  ".join(bad[:30])
                         + (f"\n  … and {len(bad) - 30} more" if len(bad) > 30 else ""))


def key_entries(data: dict, name: str) -> dict[str, dict]:
    """file path -> what the answer key says about it, for the files of this run. The page
    scores a visitor's own saves against it exactly as eval_triage.score_reviewers does."""
    key_file = review_server.key_for(data, name, review_server.LABELS)
    if not key_file.exists():
        return {}
    labels = [json.loads(l) for l in open(key_file, encoding="utf-8") if l.strip()]
    by_key = {review_server.eval_triage.label_key(l["path"]): l for l in labels if "::" not in l["path"]}
    return {path: {"action": l["expected_action"], "relevance": l["relevance"],
                   "sensitive": bool([x for x in (l.get("sensitivity") or []) if x and x != "none"])}
            for path, l in by_key.items()}


def private_fields(data: dict, issues: dict, key: dict | None = None) -> dict[str, dict]:
    """What static-demo.js needs to filter exactly as the server does, worked out with the
    server's own rules so a count and the list behind it cannot drift apart (finding 07)."""
    by_issue = {}
    for name, rows in issues.items():
        for it in rows:
            if it.get("file_uid"):
                by_issue.setdefault(it["file_uid"], []).append(name)
    out = {}
    for r in data["rows"]:
        s = data["sem"].get(r["file_uid"]) or {}
        out[r["file_uid"]] = {
            "_text": review_server.search_text(r, s),
            "_views": [v for v, keep in review_server.VIEWS.items() if keep(r, s)],
            "_group": review_server.relevance_group(r, s),
            "_sens": sorted(c for c in review_server.cue_categories(s, True) if c),
            "_cues": sorted(c for c in review_server.cue_categories(s, False) if c),
            "_categories": list(r.get("categories") or []),
            "_issues": sorted(by_issue.get(r["file_uid"], [])),
        }
        if key and r["path"] in key:
            out[r["file_uid"]]["_label"] = key[r["path"]]
    return out


def build(runs: dict[str, Path], out: Path) -> None:
    roots = {}
    for name, src in runs.items():
        if not NAME.match(name):
            raise SystemExit(f"run name {name!r}: use lowercase letters, digits and dashes")
        check_run(src)
        root = Path(json.loads((src / "run.json").read_text(encoding="utf-8")).get("root") or "")
        roots[name] = (root if root.is_absolute() else REPO / root).resolve()
    # Built beside the destination and moved into place only after the leak check passes,
    # so a build that fails leaves no site behind, not even the previous one.
    final, out = out, out.parent / f".{out.name}.building"
    for d in (final, out):
        if d.exists():
            shutil.rmtree(d)
    try:
        _build_into(runs, roots, out)
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    out.rename(final)
    print(f"static demo written to {final}")


def _build_into(runs: dict[str, Path], roots: dict[str, Path], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "web" / "app", out)
    html = (out / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="app.js"></script>', '<script src="static-demo.js"></script>\n<script src="app.js"></script>')
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    api = out / "static-api"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_runs = Path(tmp) / "runs"
        for name, src in runs.items():
            shutil.copytree(src, tmp_runs / name, ignore=shutil.ignore_patterns("decisions.jsonl", "exports.jsonl"))
        scrub = Scrubber(sorted(set(roots.values())),
                         [Path(tmp).resolve(), Path(tmp), REPO, out] + [s.resolve() for s in runs.values()])
        corpus = Corpus(sorted(set(roots.values())))
        cache = review_server.RunCache(tmp_runs)
        httpd = review_server.serve(tmp_runs, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/api"
        try:
            def save(rel: str, path: str, required: bool = True, raw: bool = False) -> bytes | None:
                code, body, _ = get(base, path)
                if code != 200:
                    if required:
                        raise SystemExit(f"{path}: HTTP {code}")
                    return None
                if not raw:
                    body = scrub.data(body)
                f = api / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(body)
                return body

            save("runs.json", "/runs")
            for name in runs:
                r = quote(name, safe="")
                d = f"runs/{name}/"
                summary = json.loads(save(d + "summary.json", f"/runs/{r}/summary"))
                summary["root"] = roots[name].name    # no machine paths in a public site
                (api / d / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
                save(d + "folders.json", f"/runs/{r}/folders")
                save(d + "dashboard.json", f"/runs/{r}/dashboard")
                score = save(d + "score.json", f"/runs/{r}/score", required=False)
                # export.csv is not saved: the page writes it from the reviewer's own saves,
                # and the published copy could only ever be an empty decision column.
                code, body, _ = get(base, f"/runs/{r}/bundle.zip")        # no reviewer name in the request
                if code != 200:
                    raise SystemExit(f"/runs/{r}/bundle.zip: HTTP {code}")
                (api / d / "bundle.zip").write_bytes(clean_bundle(body, scrub, roots[name].name))
                items = list_all(base, f"/runs/{r}/files")
                data = cache.get(name)
                extra = private_fields(data, json.loads(score)["issues"] if score else {},
                                       key_entries(data, name) if score else None)
                # Kept in the run's own order (triage.csv), which is what the server sorts
                # and exports from: ties in a sorted list and the rows of the CSV then come
                # out in the same order in the page as on the server.
                place = {row["file_uid"]: n for n, row in enumerate(data["rows"])}
                items.sort(key=lambda it: place[it["file_uid"]])
                previews = 0
                for it in items:
                    uid = it["file_uid"]
                    detail = json.loads(save(f"{d}files/{uid}.json", f"/runs/{r}/files/{quote(uid, safe='')}"))
                    it.update(extra[uid])
                    # Originals are copied only where the server will show them; the page
                    # gives the reason for the rest in place of a dead link (finding 01).
                    if (detail.get("preview") or {}).get("available"):
                        save(f"{d}files/{uid}/content", f"/runs/{r}/files/{quote(uid, safe='')}/content", raw=True)
                        previews += 1
                    if it.get("preview") != bool((detail.get("preview") or {}).get("available")):
                        raise SystemExit(f"{name}/{uid}: list and detail disagree about the preview")
                    if (detail.get("triage") or {}).get("redacted_copy"):
                        save(f"{d}files/{uid}/redacted",
                             f"/runs/{r}/files/{quote(uid, safe='')}/redacted?level=reading_room", required=False)
                (api / d / "files.json").write_text(json.dumps({"items": items}), encoding="utf-8")
                print(f"  {name}: {len(items)} files, {previews} with a preview")
            verify(api, scrub, corpus)
        finally:
            httpd.shutdown()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="site")
    ap.add_argument("--run", action="append", required=True, help="name=path to a finished run folder")
    a = ap.parse_args()
    runs = {}
    for spec in a.run:
        name, _, path = spec.partition("=")
        runs[name.strip()] = Path(path).resolve()
    build(runs, Path(a.out).resolve())


if __name__ == "__main__":
    main()
