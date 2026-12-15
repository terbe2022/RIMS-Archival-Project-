#!/bin/bash
# Run and score the triage pipeline on every labelled test accession. Offline.
# Usage: scripts/eval_all_synthetic.sh [python] [extra run_triage args...]
PY=${1:-python}; shift || true
V=validation/synthetic-accessions
run() {  # id folder extra...
  local id=$1 folder=$2; shift 2
  $PY scripts/run_triage.py --brief $V/intake/$id.json --root $V/corpus/$folder --out runs/eval/$id "$@" >runs/eval/$id.log 2>&1 \
    || { echo "$id FAILED"; tail -5 runs/eval/$id.log; return; }
  $PY scripts/eval_triage.py --run runs/eval/$id --labels $V/labels/$id/ground_truth.jsonl --json runs/eval/$id.metrics.json > runs/eval/$id.eval.txt
}
mkdir -p runs/eval
run ACC-SYN-2026-001 Achterberg_Desktop "$@"
run ACC-SYN-2026-002 ADAP_Office_Share "$@"
run ACC-SYN-2026-003 HMWC_Curatorial_Share "$@"
run ACC-PD-2026-004 PD_Image_Sensitivity_Set --no-path-cues --exclude-glob SOURCES.md "$@"
$PY - <<'PY'
import json,glob
keys=["scored","lost_high_relevance","sensitive_flagged_for_a_person","sensitive_restricted","restrict_recall","restrict_precision",
      "restricted_but_labelled_not_sensitive","system_recall","duplicate_recall","near_duplicate_recall","route_human_recall",
      "expand_recall","low_value_precision","wrongly_excluded","unread_waiting_for_model"]
ms={f.split("/")[-1].replace(".metrics.json",""):json.load(open(f)) for f in sorted(glob.glob("runs/eval/*.metrics.json"))}
print("metric".ljust(40)+"".join(k[-7:].rjust(16) for k in ms))
for k in keys: print(k.ljust(40)+"".join(str(m.get(k)).rjust(16) for m in ms.values()))
PY
