"""Build the static web demo (GitHub Pages) from finished pipeline runs.

    python scripts/build_static_demo.py --out site \
        --run "synthetic-001=runs/app_local/acc001" --run "public-domain-004=runs/pd004_qwen4_full"

Each run is served once by the real review server in this process. Every API answer the app
needs is saved as a file under site/static-api/, and the app is copied in with static-demo.js,
which answers the app's requests from those files. The result is plain files, with no server.

Only runs over the repository's test collections are accepted: synthetic accessions and the
public-domain image set under validation/synthetic-accessions/. The original files are copied
into the site for preview, so nothing private may ever be built into it.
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
            return body

    def leaks(self, body: bytes) -> list[str]:
        try:
            t = body.decode("utf-8")
        except UnicodeDecodeError:
            return []
        return [f for f in self.forbidden if f in t]


def clean_bundle(body: bytes, scrub: Scrubber, root_name: str) -> bytes:
    """The run's download with no machine path in any text member (finding 02)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = scrub.data(zin.read(info.filename))
            if info.filename == "run.json":
                meta = json.loads(data)
                meta["root"] = root_name
                data = json.dumps(meta, indent=2).encode("utf-8")
            zout.writestr(info.filename, data)
    return out.getvalue()


# Run-level files describe the run, not a collection's content, so any absolute path in
# them is a machine path, whichever machine it came from (a reused-output note carried one).
_RUN_LEVEL = {"run.json", "summary.json", "dashboard.json", "runs.json", "job.json", "REPORT.md"}
_ABS_PATH = re.compile(r"(?<![\w.])(?:[A-Za-z]:\\\\?[\w.-]|/(?:home|tmp|Users|var|mnt|root|opt|srv)/[\w.-])")


def _abs_paths(name: str, body: bytes) -> list[str]:
    if Path(name).name not in _RUN_LEVEL:
        return []
    try:
        t = body.decode("utf-8")
    except UnicodeDecodeError:
        return []
    return sorted({m.group(0) + "…" for m in _ABS_PATH.finditer(t)})


def verify(api: Path, scrub: Scrubber) -> None:
    """Fail the build if a machine path reached the site."""
    bad = []
    for f in sorted(api.rglob("*")):
        if f.suffix == ".json":
            body = f.read_bytes()
            bad += [f"{f.relative_to(api)}: {x}" for x in scrub.leaks(body) + _abs_paths(f.name, body)]
        elif f.suffix == ".zip":
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    body = z.read(n)
                    bad += [f"{f.relative_to(api)}!{n}: {x}" for x in scrub.leaks(body) + _abs_paths(n, body)]
    if bad:
        raise SystemExit("machine paths left in the site:\n  " + "\n  ".join(bad[:20]))


def private_fields(data: dict, issues: dict) -> dict[str, dict]:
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
    return out


def build(runs: dict[str, Path], out: Path) -> None:
    roots = {}
    for name, src in runs.items():
        if not NAME.match(name):
            raise SystemExit(f"run name {name!r}: use lowercase letters, digits and dashes")
        check_run(src)
        root = Path(json.loads((src / "run.json").read_text(encoding="utf-8")).get("root") or "")
        roots[name] = (root if root.is_absolute() else REPO / root).resolve()
    if out.exists():
        shutil.rmtree(out)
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
        scrub = Scrubber(sorted(set(roots.values())), [Path(tmp).resolve(), Path(tmp), REPO] + [s.resolve() for s in runs.values()])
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
                extra = private_fields(cache.get(name), json.loads(score)["issues"] if score else {})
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
            verify(api, scrub)
        finally:
            httpd.shutdown()
    print(f"static demo written to {out}")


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
