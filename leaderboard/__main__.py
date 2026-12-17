"""
python -m leaderboard <command>

  discover  [--refresh]                 list the provider's models and probe what each can do
  run       --task T [--models a,b] [--force] [--parallel N]
                                        evaluate candidates (new ones only, unless --force)
  rank      [--task T]                  rebuild the leaderboard pages from stored results
  promote   [--apply]                   show (or write) the best model per role into the
                                        profile named in config "promote"
  watch     [--apply]                   discover, run anything new on every task, rank, promote:
                                        the one command to schedule

Results: leaderboard/results/<task>.jsonl (every run, append-only),
         leaderboard/board/<task>.md|.csv|.recommendation.json (the current ranking).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import core, providers, report

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CONFIG = REPO / "config" / "leaderboard.json"


def _cfg(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _provider(cfg: dict, name: str) -> providers.Provider:
    p = cfg["providers"][name]
    return providers.Provider(name=name, base_url=p["base_url"], key_file=p.get("key_file"),
                              key_env=p.get("key_env"), exclude=p.get("exclude", []),
                              template_kwargs=p.get("template_kwargs"))


def _caps_path(name: str) -> Path:
    return HERE / "board" / f"models_{name}.json"


def discover(cfg: dict, refresh: bool = False, log=print) -> dict[str, list[dict]]:
    out = {}
    for name in cfg["providers"]:
        path = _caps_path(name)
        known = {m["model"]: m for m in (_cfg(path)["models"] if path.exists() else [])}
        prov = _provider(cfg, name)
        listed = prov.discover()
        caps = []
        for m in listed:
            if m["id"] in known and not refresh:
                caps.append(known[m["id"]])
                continue
            log(f"  probing {name}/{m['id']}")
            c = providers.probe(prov, m["id"])
            c["max_model_len"] = m.get("max_model_len")
            c["probed"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            caps.append(c)
        gone = sorted(set(known) - {m["id"] for m in listed})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": name, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "models": caps, "no_longer_listed": gone}, indent=2), encoding="utf-8")
        new = [c["model"] for c in caps if c["model"] not in known]
        log(f"  {name}: {len(caps)} models"
            + (f", new: {', '.join(new)}" if new else "") + (f", gone: {', '.join(gone)}" if gone else ""))
        out[name] = caps
    return out


def candidates(spec: core.TaskSpec, caps: dict[str, list[dict]], only: list[str] | None) -> list[core.Candidate]:
    out = []
    for role, sel in spec.candidates.items():
        if isinstance(sel, str) and sel.startswith("discover:"):
            need = sel.split(":", 1)[1]
            models = [c["model"] for c in caps.get(spec.provider, []) if c.get("chat") and c.get(need)]
        else:
            models = list(sel)
        if only:
            models = [m for m in models if m in only]
        out += [core.Candidate(model=m, role=role, provider=spec.provider) for m in models]
    return out


def rank_task(spec: core.TaskSpec, store: core.Store, log=print) -> dict:
    task = spec.build()
    rows = core.latest(store.rows(spec.name), task.version)
    ranked = core.rank(rows, spec.ranking)
    current = task.current() if hasattr(task, "current") else {}
    rec = report.write(spec.name, ranked, spec.ranking, spec.columns, HERE / "board", current)
    for role, r in rec["roles"].items():
        log(f"  {spec.name}/{role}: best {r['best']} (current {r['current']})"
            + ("  <- change recommended" if r["change"] else ""))
    return rec


def promote(cfg: dict, specs: dict, apply: bool, log=print) -> bool:
    pc = cfg.get("promote")
    if not pc:
        log("  no promote section in config")
        return False
    picks = {}
    for role, task in pc["roles"].items():
        rec_path = HERE / "board" / f"{task}.recommendation.json"
        if rec_path.exists():
            best = (_cfg(rec_path)["roles"].get(role) or {}).get("best")
            if best:
                picks[role] = best
    target = REPO / pc["file"]
    profiles = _cfg(target)
    cur = profiles.get(pc["profile"]) or profiles[pc["base"]]
    new = json.loads(json.dumps(cur))
    new.pop("_leaderboard", None)
    for role, model in picks.items():
        new.setdefault("roles", {}).setdefault(role, dict(profiles[pc["base"]]["roles"].get(role, {})))["model"] = model
    changes = {r: (((cur.get("roles") or {}).get(r) or {}).get("model"), m) for r, m in picks.items()
               if ((cur.get("roles") or {}).get(r) or {}).get("model") != m}
    if not changes and pc["profile"] in profiles:
        log(f"  {pc['profile']}: no change")
        return False
    for r, (a, b) in changes.items():
        log(f"  {pc['profile']}.{r}: {a} -> {b}")
    if not apply:
        log("  (dry run; add --apply to write it)")
        return False
    new["_leaderboard"] = {"promoted": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "from_tasks": pc["roles"], "picks": picks}
    if pc["profile"] in profiles:
        profiles[pc["profile"] + "_previous"] = profiles[pc["profile"]]
    profiles[pc["profile"]] = new
    target.write_text(json.dumps(profiles, indent=2) + "\n", encoding="utf-8")
    log(f"  wrote {pc['profile']} to {pc['file']} (old one kept as {pc['profile']}_previous)")
    return True


def run_task(spec: core.TaskSpec, caps, store, only=None, force=False, parallel=1, log=print):
    task = spec.build()
    cands = candidates(spec, caps, only)
    log(f"{spec.name} (version {task.version}): {len(cands)} candidates")
    work = HERE / "runs"
    if parallel <= 1:
        return core.run(task, cands, store, work, force=force, log=log)
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futs = [pool.submit(core.run, task, [c], store, work, force=force, log=log) for c in cands]
        return [r for f in futs for r in f.result()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m leaderboard")
    ap.add_argument("--config", default=str(CONFIG))
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover"); d.add_argument("--refresh", action="store_true")
    r = sub.add_parser("run"); r.add_argument("--task", required=True); r.add_argument("--models")
    r.add_argument("--force", action="store_true"); r.add_argument("--parallel", type=int, default=1)
    k = sub.add_parser("rank"); k.add_argument("--task")
    p = sub.add_parser("promote"); p.add_argument("--apply", action="store_true")
    w = sub.add_parser("watch"); w.add_argument("--apply", action="store_true")
    w.add_argument("--parallel", type=int, default=2)
    a = ap.parse_args(argv)

    cfg = _cfg(Path(a.config))
    specs = core.load_config(a.config)
    store = core.Store(HERE / "results")

    def caps():
        return {n: _cfg(_caps_path(n))["models"] for n in cfg["providers"] if _caps_path(n).exists()}

    if a.cmd == "discover":
        discover(cfg, a.refresh)
    elif a.cmd == "run":
        c = caps() or discover(cfg)
        run_task(specs[a.task], c, store, a.models.split(",") if a.models else None, a.force, a.parallel)
        rank_task(specs[a.task], store)
    elif a.cmd == "rank":
        for name, spec in specs.items():
            if not a.task or a.task == name:
                rank_task(spec, store)
    elif a.cmd == "promote":
        promote(cfg, specs, a.apply)
    elif a.cmd == "watch":
        c = discover(cfg)
        for name, spec in specs.items():
            run_task(spec, c, store, parallel=a.parallel)
            rank_task(spec, store)
        promote(cfg, specs, a.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
