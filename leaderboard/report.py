"""report.py: write the leaderboard as Markdown, CSV and a machine-readable recommendation."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from .core import Ranking


def _fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.3f}" if abs(v) < 10 else f"{v:.1f}"
    return str(v)


def write(task: str, ranked: dict[str, list[dict]], ranking: Ranking, columns: list[str],
          out_dir: Path, current: dict[str, str] | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    current = current or {}
    md = [f"# Leaderboard: {task}", "",
          f"Updated {now}. Ranked by **{ranking.primary}** "
          f"({'higher' if ranking.higher_is_better else 'lower'} is better) among models that pass every gate.", "",
          "Gates: " + ("; ".join(f"`{g.metric} {g.op} {g.value}`" for g in ranking.gates) or "none"), ""]
    rec = {"task": task, "updated": now, "roles": {}}
    rows_csv = []
    for role, rows in sorted(ranked.items()):
        md += [f"## Role: {role}", "",
               "| Rank | Model | Eligible | " + " | ".join(columns) + " | Why not eligible |",
               "|---|---|---|" + "---|" * len(columns) + "---|"]
        for r in rows:
            m = r.get("metrics") or {}
            tag = " (current)" if current.get(role) == r["model"] else ""
            md.append(f"| {r['rank']} | `{r['model']}`{tag} | {'yes' if r['eligible'] else 'no'} | "
                      + " | ".join(_fmt(m.get(c)) for c in columns)
                      + f" | {'; '.join(r['gate_failures'])[:160]} |")
            rows_csv.append({"task": task, "role": role, "rank": r["rank"], "model": r["model"],
                             "eligible": r["eligible"], "status": r["status"],
                             **{c: m.get(c) for c in columns},
                             "gate_failures": "; ".join(r["gate_failures"]), "finished": r["finished"]})
        best = next((r for r in rows if r["eligible"]), None)
        rec["roles"][role] = {"best": best["model"] if best else None,
                              "current": current.get(role),
                              "change": bool(best and best["model"] != current.get(role)),
                              "metrics": best["metrics"] if best else None}
        md += ["", f"**Best for {role}:** " + (f"`{best['model']}`" if best else "no model passes every gate")
               + (f" (current: `{current[role]}`)" if current.get(role) else ""), ""]
    (out_dir / f"{task}.md").write_text("\n".join(md), encoding="utf-8")
    if rows_csv:
        with (out_dir / f"{task}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows_csv[0]))
            w.writeheader()
            w.writerows(rows_csv)
    (out_dir / f"{task}.recommendation.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec
