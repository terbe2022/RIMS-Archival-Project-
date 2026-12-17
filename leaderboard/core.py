"""
core.py: the project-independent part of the model leaderboard.

A *task* is anything that can run one candidate model in one role and return metrics.
The core does not know what the metrics mean. The task config says which metrics are
hard gates (a model that fails one cannot win, however good it is otherwise), which one
ranks the rest, and which break ties.

Results are append-only JSONL, one row per (task, role, model, config) run, so the
leaderboard is a record of every evaluation, not just the latest numbers. A run is
skipped when an identical one (same task version, model and settings) already passed,
which is what makes "plug in a new model and re-run" cheap: only the new model runs.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import operator
import threading
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Protocol

OPS: dict[str, Callable[[Any, Any], bool]] = {
    "==": operator.eq, "<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt,
}


@dataclass(frozen=True)
class Candidate:
    model: str
    role: str
    provider: str = "default"
    settings: dict = field(default_factory=dict)

    def key(self) -> str:
        return hashlib.sha256(json.dumps(
            {"m": self.model, "r": self.role, "p": self.provider, "s": self.settings},
            sort_keys=True).encode()).hexdigest()[:16]


class Task(Protocol):
    name: str
    version: str
    roles: list[str]

    def run(self, cand: Candidate, workdir: Path) -> dict: ...


@dataclass
class Gate:
    metric: str
    op: str
    value: Any

    def check(self, metrics: dict) -> tuple[bool, str]:
        v = metrics.get(self.metric)
        if v is None:
            return False, f"{self.metric} missing"
        ok = OPS[self.op](v, self.value)
        return ok, "" if ok else f"{self.metric}={v} (needs {self.op} {self.value})"


@dataclass
class Ranking:
    primary: str
    higher_is_better: bool = True
    tiebreak: list[tuple[str, bool]] = field(default_factory=list)   # (metric, higher_is_better)
    gates: list[Gate] = field(default_factory=list)


@dataclass
class TaskSpec:
    """One entry of the leaderboard config: which adapter, its parameters, how to rank."""
    name: str
    adapter: str                      # "package.module:Class"
    params: dict
    ranking: Ranking
    candidates: dict                  # {"role": [models]} or {"role": "discover:vision|json|chat"}
    provider: str = "default"
    columns: list[str] = field(default_factory=list)

    def build(self) -> Task:
        mod, cls = self.adapter.split(":")
        return getattr(importlib.import_module(mod), cls)(name=self.name, **self.params)


def load_config(path: str | Path) -> dict[str, TaskSpec]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    specs = {}
    for name, t in data["tasks"].items():
        r = t["ranking"]
        specs[name] = TaskSpec(
            name=name, adapter=t["adapter"], params=t.get("params", {}),
            candidates=t.get("candidates", {}), provider=t.get("provider", "default"),
            columns=r.get("columns", []),
            ranking=Ranking(primary=r["primary"], higher_is_better=r.get("higher_is_better", True),
                            tiebreak=[(m, hib) for m, hib in r.get("tiebreak", [])],
                            gates=[Gate(**g) for g in r.get("gates", [])]))
    return specs


class Store:
    """Append-only results, one JSONL file per task."""

    _lock = threading.Lock()

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, task: str) -> Path:
        return self.root / f"{task}.jsonl"

    def rows(self, task: str) -> list[dict]:
        p = self.path(task)
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

    def append(self, row: dict) -> None:
        with self._lock, self.path(row["task"]).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    def done(self, task: str, version: str, cand: Candidate) -> Optional[dict]:
        for r in reversed(self.rows(task)):
            if r["task_version"] == version and r["candidate_key"] == cand.key() and r["status"] == "ok":
                return r
        return None


def run(task: Task, cands: Iterable[Candidate], store: Store, workroot: Path, *,
        force: bool = False, log: Callable[[str], None] = print) -> list[dict]:
    out = []
    for c in cands:
        prev = None if force else store.done(task.name, task.version, c)
        if prev:
            log(f"  = {c.role:<7} {c.model:<32} cached ({prev['finished'][:16]})")
            out.append(prev)
            continue
        work = workroot / task.name / f"{c.role}__{c.model.replace('/', '_')}__{c.key()}"
        work.mkdir(parents=True, exist_ok=True)
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        t0 = time.perf_counter()
        log(f"  > {c.role:<7} {c.model:<32} running")
        try:
            metrics, status, error = task.run(c, work), "ok", None
        except Exception as e:  # a model that crashes the task is a result, not a reason to stop
            metrics, status = {}, "error"
            error = f"{type(e).__name__}: {e}"
            (work / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        row = {"task": task.name, "task_version": task.version, "role": c.role, "model": c.model,
               "provider": c.provider, "settings": c.settings, "candidate_key": c.key(),
               "status": status, "error": error, "metrics": metrics, "workdir": str(work),
               "started": started, "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "wall_seconds": round(time.perf_counter() - t0, 1)}
        store.append(row)
        log(f"  {'✓' if status == 'ok' else '✗'} {c.role:<7} {c.model:<32} "
            f"{row['wall_seconds']}s {error or ''}")
        out.append(row)
    return out


def latest(rows: list[dict], version: Optional[str] = None) -> list[dict]:
    """Newest row per (role, candidate), optionally only for one task version."""
    seen: dict[tuple, dict] = {}
    for r in rows:
        if version and r["task_version"] != version:
            continue
        seen[(r["role"], r["candidate_key"])] = r
    return list(seen.values())


def rank(rows: list[dict], ranking: Ranking) -> dict[str, list[dict]]:
    """Per role: eligible models first (all gates passed), ordered by primary then
    tie-breaks; then the ones that failed a gate or errored, with the reasons."""
    by_role: dict[str, list[dict]] = {}
    for r in rows:
        r = dict(r)
        fails = []
        if r["status"] != "ok":
            fails.append(r.get("error") or "run failed")
        else:
            for g in ranking.gates:
                ok, why = g.check(r["metrics"])
                if not ok:
                    fails.append(why)
        r["gate_failures"] = fails
        r["eligible"] = not fails
        by_role.setdefault(r["role"], []).append(r)

    def sort_key(r):
        m = r.get("metrics") or {}
        keys = [(m.get(ranking.primary), ranking.higher_is_better)] + \
               [(m.get(k), hib) for k, hib in ranking.tiebreak]
        out = [0 if r["eligible"] else 1]
        for v, hib in keys:
            v = float("-inf") if v is None else v
            out.append(-v if hib else v)
        return out

    for role in by_role:
        by_role[role].sort(key=sort_key)
        for i, r in enumerate(by_role[role], 1):
            r["rank"] = i
    return by_role


def winners(ranked: dict[str, list[dict]]) -> dict[str, Optional[dict]]:
    return {role: next((r for r in rows if r["eligible"]), None) for role, rows in ranked.items()}
