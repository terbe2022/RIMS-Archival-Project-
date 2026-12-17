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
import json
import re
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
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


def build(runs: dict[str, Path], out: Path) -> None:
    for name, src in runs.items():
        if not NAME.match(name):
            raise SystemExit(f"run name {name!r}: use lowercase letters, digits and dashes")
        check_run(src)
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
        httpd = review_server.serve(tmp_runs, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/api"
        try:
            def save(rel: str, path: str, required: bool = True) -> bytes | None:
                code, body, _ = get(base, path)
                if code != 200:
                    if required:
                        raise SystemExit(f"{path}: HTTP {code}")
                    return None
                f = api / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(body)
                return body

            save("runs.json", "/runs")
            for name in runs:
                r = quote(name, safe="")
                d = f"runs/{name}/"
                summary = json.loads(save(d + "summary.json", f"/runs/{r}/summary"))
                summary["root"] = Path(summary.get("root") or "").name    # no machine paths in a public site
                (api / d / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
                save(d + "folders.json", f"/runs/{r}/folders")
                save(d + "dashboard.json", f"/runs/{r}/dashboard")
                save(d + "score.json", f"/runs/{r}/score", required=False)
                save(d + "export.csv", f"/runs/{r}/export.csv")
                save(d + "bundle.zip", f"/runs/{r}/bundle.zip?by=demo")
                items = json.loads(get(base, f"/runs/{r}/files?limit=2000")[1])["items"]
                views = {}
                for v in review_server.VIEWS:
                    for it in json.loads(get(base, f"/runs/{r}/files?limit=2000&view={v}")[1])["items"]:
                        views.setdefault(it["file_uid"], []).append(v)
                for it in items:
                    uid = it["file_uid"]
                    detail = json.loads(save(f"{d}files/{uid}.json", f"/runs/{r}/files/{quote(uid, safe='')}"))
                    it["_summary"] = (detail.get("triage") or {}).get("summary", "")
                    it["_views"] = views.get(uid, [])
                    save(f"{d}files/{uid}/content", f"/runs/{r}/files/{quote(uid, safe='')}/content", required=False)
                    if (detail.get("triage") or {}).get("redacted_copy"):
                        save(f"{d}files/{uid}/redacted",
                             f"/runs/{r}/files/{quote(uid, safe='')}/redacted?level=reading_room", required=False)
                (api / d / "files.json").write_text(json.dumps({"items": items}), encoding="utf-8")
                print(f"  {name}: {len(items)} files")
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
