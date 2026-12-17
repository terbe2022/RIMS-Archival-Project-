# Model leaderboard

New models keep appearing on the hosted service. The leaderboard answers one question for each
pipeline role: **which model gives the archive the best results today, without breaking anything
that must not break?** When a better one appears, it can replace the current one in a single command.

## How it works

1. **Discover.** It lists the provider's models and runs three tiny probes on any it hasn't seen: can it chat,
   can it return JSON, can it read an image. Results: `leaderboard/board/models_<provider>.json`.
2. **Run.** For each task (one per pipeline role), every capable model goes into a copy of the base profile,
   the real pipeline runs end to end on the labelled test accessions, and `scripts/eval_triage.py` scores it.
   `config/model_profiles.json` is never touched during a run.
3. **Rank.** First the **gates**, which are hard requirements: no lost high-relevance file, nothing wrongly excluded,
   no file left unread, at least 95% of sensitive images sent to a person, and at most 5% failed calls. A model that
   fails any gate cannot win, however good its other numbers are. The rest are ranked by restrict F1, with ties broken
   by false alarms, then speed.
4. **Promote.** The winner for each role is written to the `lumen_best` profile. The old one is kept as
   `lumen_best_previous`, so a bad promotion can be undone.

Every run is appended to `leaderboard/results/<task>.jsonl` and never overwritten. A run is skipped when the same
model was already scored on the same version of the task. The version changes when the answer keys, the scorer
or the triage rules change, so a new model costs one run, and a changed answer key re-runs everything.

## Commands (on the server, where the key file lives)

```bash
python -m leaderboard discover              # what's available, what each model can do
python -m leaderboard run --task archive_vision --parallel 2
python -m leaderboard run --task archive_text --models qwen3.8-27b,gemma-4-31b-it
python -m leaderboard rank                  # rebuild leaderboard/board/*.md from stored results
python -m leaderboard promote               # dry run: what would change
python -m leaderboard promote --apply       # write the winners into lumen_best
python -m leaderboard watch --apply         # all of the above; the one to schedule weekly
```

The current tables are in `leaderboard/board/archive_vision.md` and `leaderboard/board/archive_text.md`.

## Using it for another project

`leaderboard/core.py`, `providers.py` and `report.py` know nothing about archives. A new project needs:

- **A task adapter:** a class with `name`, `version`, `roles` and `run(candidate, workdir) -> metrics`.
  `leaderboard/tasks/archive_triage.py` is the example.
- **An entry in a config file** like `config/leaderboard.json`: the adapter, its parameters, the gates, the
  primary metric and the columns to show.

Run with `python -m leaderboard --config path/to/other.json ...`.

## Limits

- The test accessions are small: 70 images, and about 450 synthetic files across three accessions. Scores
  separate good models from bad ones, but a 1–2 point gap between two good models is within noise.
- Each model is scored once, at its default settings. Prompts and output limits are held fixed, so a model
  that needs a different prompt can look worse than it is.
- `promote --apply` changes which model the pipeline uses. Read the table before applying it on a schedule.
