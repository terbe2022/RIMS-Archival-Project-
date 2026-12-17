"""The leaderboard core with a fake task: gates, ranking, caching, errors, promotion."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leaderboard import core, report  # noqa: E402
from leaderboard.tasks.archive_triage import ArchiveTriage, frac  # noqa: E402

SCORES = {"good": {"f1": 0.8, "lost": 0, "secs": 3.0},
          "fast": {"f1": 0.8, "lost": 0, "secs": 1.0},
          "unsafe": {"f1": 0.95, "lost": 2, "secs": 1.0},
          "weak": {"f1": 0.4, "lost": 0, "secs": 1.0}}


class Fake:
    name, version, roles = "fake", "v1", ["vision"]

    def __init__(self):
        self.calls = 0

    def run(self, cand, work):
        self.calls += 1
        if cand.model == "broken":
            raise RuntimeError("model returned nothing")
        return dict(SCORES[cand.model])


RANKING = core.Ranking(primary="f1", tiebreak=[("secs", False)],
                       gates=[core.Gate("lost", "==", 0)])


def test_rank_gates_and_tiebreak(tmp_path):
    t, store = Fake(), core.Store(tmp_path / "r")
    cands = [core.Candidate(m, "vision") for m in ["good", "fast", "unsafe", "weak", "broken"]]
    core.run(t, cands, store, tmp_path / "w", log=lambda *_: None)
    ranked = core.rank(core.latest(store.rows("fake")), RANKING)["vision"]
    order = [r["model"] for r in ranked]
    assert order[:3] == ["fast", "good", "weak"]          # unsafe has the best f1 but fails the gate
    assert {r["model"] for r in ranked if not r["eligible"]} == {"unsafe", "broken"}
    assert core.winners({"vision": ranked})["vision"]["model"] == "fast"
    broken = next(r for r in ranked if r["model"] == "broken")
    assert "model returned nothing" in broken["gate_failures"][0]


def test_only_new_models_run_again(tmp_path):
    t, store = Fake(), core.Store(tmp_path / "r")
    core.run(t, [core.Candidate("good", "vision")], store, tmp_path / "w", log=lambda *_: None)
    core.run(t, [core.Candidate("good", "vision"), core.Candidate("weak", "vision")],
             store, tmp_path / "w", log=lambda *_: None)
    assert t.calls == 2
    t.version = "v2"                                        # answer key changed: everything reruns
    core.run(t, [core.Candidate("good", "vision")], store, tmp_path / "w", log=lambda *_: None)
    assert t.calls == 3


def test_report_marks_change(tmp_path):
    t, store = Fake(), core.Store(tmp_path / "r")
    core.run(t, [core.Candidate(m, "vision") for m in SCORES], store, tmp_path / "w", log=lambda *_: None)
    ranked = core.rank(core.latest(store.rows("fake")), RANKING)
    rec = report.write("fake", ranked, RANKING, ["f1", "lost", "secs"], tmp_path / "b", {"vision": "good"})
    assert rec["roles"]["vision"] == {**rec["roles"]["vision"], "best": "fast", "current": "good", "change": True}
    md = (tmp_path / "b" / "fake.md").read_text(encoding="utf-8")
    assert "`good` (current)" in md and "lost=2" in md


def test_archive_aggregate():
    assert frac("12/40 (30%)") == (12, 40) and frac("n/a") == (0, 0)
    t = ArchiveTriage.__new__(ArchiveTriage)
    per = {"A": {"eval": {"lost_high_relevance": 0, "wrongly_excluded": 0, "unread_waiting_for_model": 0,
                          "sensitive_flagged_for_a_person": "9/10 (90%)", "lookalike_false_positives": "1/4 (25%)",
                          "route_human_recall": "3/3 (100%)", "restrict_expected": 10,
                          "restrict_recall": 0.6, "restrict_precision": 0.5},
                 "run": {"total_seconds": 10, "model_calls": {"backends": {"vision": {
                     "calls": 20, "failures": 1, "repairs": 2, "seconds": 40.0}}}}}}
    m = t.aggregate(per)
    assert m["restrict_recall"] == 0.6 and m["restrict_precision"] == 0.5
    assert m["restrict_f1"] == round(2 * 0.6 * 0.5 / 1.1, 3)
    assert m["sensitive_to_a_person"] == 0.9 and m["call_failure_rate"] == 0.05
    assert m["mean_call_seconds"] == 2.0


def test_config_loads():
    specs = core.load_config(Path(__file__).resolve().parents[1] / "config" / "leaderboard.json")
    assert {"archive_vision", "archive_text"} <= set(specs)
    for s in specs.values():
        task = s.build()
        assert task.version and task.roles
