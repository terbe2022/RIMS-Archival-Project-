"""The static demo answers the app from files, with its own copy of the review server's rules
(web/app/static-demo.js). This runs that file under Node against a small made-up fixture:
retry after a failed read, file-list filters, saving a review in two steps, progress counts
and the downloads made in the browser (demo review 2026-12-17, findings 02, 04, 07, 11, 13).
"""
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def test_static_demo_matches_server_rules():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    for f in ("web/app/static-demo.js",):
        chk = subprocess.run([node, "--check", str(REPO / f)], capture_output=True, text=True)
        assert chk.returncode == 0, chk.stderr
    r = subprocess.run([node, str(REPO / "tests" / "static_demo_check.mjs"), str(REPO)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "static demo checks passed" in r.stdout
