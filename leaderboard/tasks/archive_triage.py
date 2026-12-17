"""
archive_triage.py: score one model in one pipeline role on the labelled test accessions.

The candidate model is dropped into a copy of a base profile (only its role changes),
the real pipeline runs end to end on each accession with that profile, and
scripts/eval_triage.py scores the result against the answer key. So what is measured
is what the archive would actually get from the model, not a side benchmark.

Nothing in config/model_profiles.json changes during a run: the candidate profile is
written to the run's own folder and passed with AW_MODEL_PROFILES.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from leaderboard.core import Candidate

REPO = Path(__file__).resolve().parents[2]
_FRAC = re.compile(r"^\s*(\d+)\s*/\s*(\d+)")


def frac(v) -> tuple[int, int]:
    """eval_triage writes some rates as '12/40 (30%)'."""
    m = _FRAC.match(str(v or ""))
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


class ArchiveTriage:
    def __init__(self, name: str, role: str, accessions: list[dict], base_profile: str,
                 model_budget: float = 1.0, timeout_minutes: int = 120, python: str | None = None):
        self.name, self.role = name, role
        self.roles = [role]
        self.accessions = accessions
        self.base_profile = base_profile
        self.model_budget = model_budget
        self.timeout = timeout_minutes * 60
        self.python = python or sys.executable
        # The version changes when the answer keys, the scorer, the pipeline's scoring
        # rules or this task's settings change, so old results are not mixed with new.
        parts = [json.dumps([accessions, base_profile, model_budget], sort_keys=True)]
        for a in accessions:
            parts.append(_sha(REPO / a["labels"]))
        for f in ("scripts/eval_triage.py", "src/workbench/triage.py", "src/workbench/semantic.py"):
            p = REPO / f
            if p.exists():
                parts.append(_sha(p))
        self.version = hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]

    def _profiles(self, cand: Candidate, work: Path) -> Path:
        base = json.loads((REPO / "config" / "model_profiles.json").read_text(encoding="utf-8"))
        prof = json.loads(json.dumps(base[self.base_profile]))
        role = prof.setdefault("roles", {}).setdefault(self.role, {})
        role["model"] = cand.model
        role.update(cand.settings)
        path = work / "profiles.json"
        path.write_text(json.dumps({"candidate": prof}, indent=2), encoding="utf-8")
        return path

    def run(self, cand: Candidate, work: Path) -> dict:
        env = {**os.environ, "AW_MODEL_PROFILES": str(self._profiles(cand, work))}
        per = {}
        for a in self.accessions:
            out = work / a["id"]
            cmd = [self.python, str(REPO / "scripts" / "run_triage.py"),
                   "--brief", str(REPO / a["intake"]), "--root", str(REPO / a["root"]),
                   "--out", str(out), "--model-profile", "candidate", "--allow-remote",
                   "--model-budget", str(self.model_budget)]
            if a.get("no_path_cues"):
                # test sets filed in folders named after their labels: folder names would leak the answer
                cmd.append("--no-path-cues")
            log = (work / f"{a['id']}.log").open("w", encoding="utf-8")
            rc = subprocess.run(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT,
                                timeout=self.timeout).returncode
            log.close()
            if rc != 0:
                raise RuntimeError(f"pipeline exited {rc} on {a['id']} (see {a['id']}.log)")
            mj = out / "eval_metrics.json"
            rc = subprocess.run([self.python, str(REPO / "scripts" / "eval_triage.py"), "--run", str(out),
                                 "--labels", str(REPO / a["labels"]), "--json", str(mj)],
                                cwd=REPO, capture_output=True, text=True, timeout=600).returncode
            if rc != 0:
                raise RuntimeError(f"scorer exited {rc} on {a['id']}")
            per[a["id"]] = {"eval": json.loads(mj.read_text(encoding="utf-8")),
                            "run": json.loads((out / "run.json").read_text(encoding="utf-8"))}
        return self.aggregate(per)

    def aggregate(self, per: dict) -> dict:
        s = {"lost_high_relevance": 0, "wrongly_excluded": 0, "unread": 0,
             "sens_flag": 0, "sens_lab": 0, "look_fp": 0, "look_n": 0,
             "r_hit": 0, "r_exp": 0, "r_false": 0, "human_hit": 0, "human_exp": 0,
             "calls": 0, "failures": 0, "repairs": 0, "model_seconds": 0.0, "total_seconds": 0.0}
        for acc, d in per.items():
            e, r = d["eval"], d["run"]
            s["lost_high_relevance"] += e.get("lost_high_relevance", 0)
            s["wrongly_excluded"] += e.get("wrongly_excluded", 0)
            s["unread"] += e.get("unread_waiting_for_model", 0) or 0
            a, b = frac(e.get("sensitive_flagged_for_a_person")); s["sens_flag"] += a; s["sens_lab"] += b
            a, b = frac(e.get("lookalike_false_positives")); s["look_fp"] += a; s["look_n"] += b
            a, b = frac(e.get("route_human_recall")); s["human_hit"] += a; s["human_exp"] += b
            exp = e.get("restrict_expected", 0) or 0
            hit = round((e.get("restrict_recall") or 0) * exp)
            prec = e.get("restrict_precision") or 0
            s["r_hit"] += hit; s["r_exp"] += exp
            s["r_false"] += round(hit / prec - hit) if prec else 0
            for be in ((r.get("model_calls") or {}).get("backends") or {}).values():
                s["calls"] += be.get("calls", 0)
                s["failures"] += be.get("failures", 0)
                s["repairs"] += be.get("repairs", 0)
                s["model_seconds"] += be.get("seconds", 0.0)
            s["total_seconds"] += r.get("total_seconds", 0.0)
        rec = s["r_hit"] / s["r_exp"] if s["r_exp"] else None
        prec = s["r_hit"] / (s["r_hit"] + s["r_false"]) if (s["r_hit"] + s["r_false"]) else None
        f1 = 2 * rec * prec / (rec + prec) if rec and prec else 0.0
        div = lambda a, b: round(a / b, 3) if b else None
        return {
            "lost_high_relevance": s["lost_high_relevance"],
            "wrongly_excluded": s["wrongly_excluded"],
            "unread_after_run": s["unread"],
            "sensitive_to_a_person": div(s["sens_flag"], s["sens_lab"]),
            "restrict_recall": round(rec, 3) if rec is not None else None,
            "restrict_precision": round(prec, 3) if prec is not None else None,
            "restrict_f1": round(f1, 3),
            "lookalike_false_positive_rate": div(s["look_fp"], s["look_n"]),
            "route_human_recall": div(s["human_hit"], s["human_exp"]),
            "model_calls": s["calls"],
            "call_failure_rate": div(s["failures"], s["calls"]) or 0.0,
            "json_repair_rate": div(s["repairs"], s["calls"]) or 0.0,
            "mean_call_seconds": div(s["model_seconds"], s["calls"]),
            "total_seconds": round(s["total_seconds"], 1),
            "per_accession": {k: {kk: v["eval"].get(kk) for kk in
                                  ("lost_high_relevance", "restrict_recall", "restrict_precision",
                                   "sensitive_flagged_for_a_person", "lookalike_false_positives")}
                              for k, v in per.items()},
        }

    def current(self) -> dict:
        base = json.loads((REPO / "config" / "model_profiles.json").read_text(encoding="utf-8"))
        return {self.role: ((base.get(self.base_profile) or {}).get("roles") or {}).get(self.role, {}).get("model")}
