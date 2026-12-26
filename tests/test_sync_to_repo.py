"""Synthetic regressions for scripts/sync_to_repo.py; no real server content."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/sync_to_repo.py"
# Assembled at run time so this file never contains a credential-shaped line.
FAKE_SSN = "-".join(["123", "45", "6789"])
FAKE_KEY = "pass" + "word" + ' = "synthetic-value-1"'


class SyncToRepo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "server"
        self.repo = self.root / "clone"
        self.outside = self.root / "outside"
        for folder in ("scripts", "workbench/schema/rules", "web", "intake", "docs"):
            (self.work / folder).mkdir(parents=True)
        (self.repo / ".git").mkdir(parents=True)
        self.outside.mkdir()
        (self.work / "scripts/ok.py").write_text("print('synthetic')\n", encoding="utf-8")

    def run_sync(self, *extra):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--repo", str(self.repo), *extra],
                              cwd=self.work, capture_output=True, text=True)

    def repo_files(self):
        return sorted(p.relative_to(self.repo).as_posix() for p in self.repo.rglob("*")
                      if p.is_file() or p.is_symlink())

    def test_default_is_a_dry_run(self):
        proc = self.run_sync()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("+ scripts/ok.py", proc.stdout)
        self.assertIn("nothing written", proc.stdout)
        self.assertEqual(self.repo_files(), [])

    def test_apply_copies_allow_listed_code_only(self):
        (self.work / "workbench/core.py").write_text("X = 1\n", encoding="utf-8")
        (self.work / "workbench/schema/rules/r.py").write_text("R = 1\n", encoding="utf-8")
        # None of these may travel: wrong type, wrong folder, nested, hidden, named data.
        for rel in ("scripts/manifest.parquet", "scripts/notes.txt", "scripts/SHOUT.PY",
                    "scripts/.hidden.py", "scripts/pii_map.py", "scripts/PII_MAP_v2.py",
                    "scripts/nested/deep.py", "runs/out.py", "data/a.py",
                    "intake/ACC-2026-999.json", "docs/unreviewed.md", "web/other.html"):
            path = self.work / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic\n", encoding="utf-8")
        proc = self.run_sync("--apply")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.repo_files(), ["scripts/ok.py", "src/schema/rules/r.py",
                                             "src/workbench/core.py"])
        again = self.run_sync("--apply")
        self.assertIn("0 to copy, 3 unchanged", again.stdout)

    def test_apply_and_dry_run_conflict_and_force_is_refused(self):
        self.assertEqual(self.run_sync("--apply", "--dry-run").returncode, 2)
        self.assertEqual(self.run_sync("--apply", "--force").returncode, 2)
        self.assertEqual(self.repo_files(), [])

    def test_content_patterns_block_everything(self):
        cases = {"ssn.py": "# " + FAKE_SSN + "\n", "cred.py": FAKE_KEY + "\n",
                 "json_cred.py": '{"pass' + 'word": "synthetic-value-1"}\n',
                 "key.py": "-----BEGIN RSA " + "PRIVATE KEY-----\n",
                 "share.py": "P = '/var/advanalytics/x/" + "uploads'\n"}
        for name, text in cases.items():
            with self.subTest(name):
                path = self.work / "scripts" / name
                path.write_text(text, encoding="utf-8")
                proc = self.run_sync("--apply")
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("! scripts/" + name, proc.stdout)
                # A blocked file stops the whole sync, including clean files.
                self.assertEqual(self.repo_files(), [])
                path.unlink()

    def test_uncheckable_content_is_blocked_not_passed(self):
        cases = {"utf16.py": ("# " + FAKE_SSN + "\n").encode("utf-16"),
                 "binary.py": b"\x00\x01\x02", "latin.py": b"# caf\xe9\n",
                 "huge.py": b"#" * (2 * 1024 * 1024 + 1)}
        for name, data in cases.items():
            with self.subTest(name):
                path = self.work / "scripts" / name
                path.write_bytes(data)
                proc = self.run_sync("--apply")
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("! scripts/" + name, proc.stdout)
                self.assertEqual(self.repo_files(), [])
                path.unlink()

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "permission bits are not enforced")
    def test_unreadable_file_is_blocked(self):
        path = self.work / "scripts/locked.py"
        path.write_text("X = 1\n", encoding="utf-8")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        proc = self.run_sync("--apply")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("! scripts/locked.py", proc.stdout)

    def test_symlinked_source_file_or_directory_is_blocked(self):
        secret = self.outside / "manifest.parquet"
        secret.write_text("synthetic private rows\n", encoding="utf-8")
        (self.work / "scripts/innocent.py").symlink_to(secret)
        proc = self.run_sync("--apply")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("! scripts/innocent.py: symlink", proc.stdout)
        self.assertEqual(self.repo_files(), [])
        (self.work / "scripts/innocent.py").unlink()

        (self.outside / "leak.py").write_text("X = 1\n", encoding="utf-8")
        (self.work / "workbench/schema/rules").rmdir()
        (self.work / "workbench/schema").rmdir()
        (self.work / "workbench").rmdir()
        (self.work / "workbench").symlink_to(self.outside, target_is_directory=True)
        proc = self.run_sync("--apply")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("! workbench/leak.py: symlink", proc.stdout)
        self.assertEqual(self.repo_files(), [])

    def test_symlinked_destination_is_not_written_through(self):
        (self.repo / "scripts").symlink_to(self.outside, target_is_directory=True)
        proc = self.run_sync("--apply")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_include_doc_takes_one_literal_markdown_name(self):
        (self.work / "docs/reviewed.md").write_text("# ok\n", encoding="utf-8")
        (self.work / "docs/other.md").write_text("# not selected\n", encoding="utf-8")
        for bad in ("*.md", "[a-z]*.md", "?eviewed.md", "../reviewed.md", "sub/reviewed.md",
                    ".md", "reviewed.txt", "reviewed.MD"):
            with self.subTest(bad):
                self.assertEqual(self.run_sync("--apply", "--include-doc", bad).returncode, 2)
                self.assertEqual(self.repo_files(), [])
        proc = self.run_sync("--apply", "--include-doc", "reviewed.md")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.repo_files(), ["docs/reviewed.md", "scripts/ok.py"])

    def test_refuses_canonical_checkout_and_same_directory(self):
        (self.work / "src/workbench").mkdir(parents=True)
        self.assertEqual(self.run_sync("--apply").returncode, 2)
        (self.work / "src/workbench").rmdir()
        (self.work / ".git").mkdir()
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--repo", ".", "--apply"],
                              cwd=self.work, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_repository_sources_pass_their_own_content_check(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sync_to_repo", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # The files this script exists to carry must not trip the added patterns.
        for pattern in ("scripts/*.py", "src/workbench/**/*.py", "src/schema/**/*.py",
                        "web/accession-workbench.html", "intake/accession_registry.json"):
            for path in ROOT.glob(pattern):
                self.assertEqual(module.leaks_in(path), [], str(path))


if __name__ == "__main__":
    unittest.main()
