#!/usr/bin/env bash
# Rebuild the four runs behind the public Workbench demo, then the static site.
#
#   scripts/rebuild_demo_runs.sh <previous 004 semantic_layer.jsonl> [runs dir] [site dir] [python]
#
# The runs are stamped with the date of the first published build, so every file keeps the
# identifier it has in the published demo and in the reviews that cite it.
# 001-003 are synthetic and use plain code only. 004 reuses the model answers of the earlier
# run (the semantic_layer.jsonl inside its downloaded results), so no model is called.
#
# Three fixtures of accession 003 are left out of Git by .gitignore (*.csv, Thumbs.db,
# .DS_Store). They are written here if missing, with the bytes the generator writes
# (validation/synthetic-accessions/generator/acc003.py), or the run would be three files short.
set -euo pipefail
cd "$(dirname "$0")/.."
PREV=${1:?path to the previous 004 semantic_layer.jsonl}
OUT=${2:-runs/demo}
SITE=${3:-site}
PY=${4:-python3}
V=validation/synthetic-accessions
RECEIVED=2026-12-16

$PY - "$V/corpus/HMWC_Curatorial_Share" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1])
fixtures = {
    "Admin/Student_Workers/I9_tracking_2020.csv":
        b"name,start_date,ssn_last4,i9_verified\nJordan Pak,2019-08-26,1234,yes\n"
        b"Amira Haddad,2020-01-21,5521,yes\nLuis Romero,2020-01-21,0087,pending\n",
    "Collections/Catalog_Photos/Thumbs.db": bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504,
    "Desktop_dump/.DS_Store": b"\0\0\0\1Bud1" + b"\0" * 120,
}
for rel, data in fixtures.items():
    p = root / rel
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        print(f"  restored fixture {rel}")
PYEOF

mkdir -p "$OUT"
run() { # run-name accession-id corpus-folder [extra run_triage args]
  local name=$1 id=$2 folder=$3; shift 3
  $PY scripts/run_triage.py --brief "$V/intake/$id.json" --root "$V/corpus/$folder" --out "$OUT/$name" \
      --received "$RECEIVED" "$@" >"$OUT/$name.log" 2>&1 || { tail -5 "$OUT/$name.log"; exit 1; }
  tail -3 "$OUT/$name.log" | head -1
}
run synthetic-desktop-001    ACC-SYN-2026-001 Achterberg_Desktop
run synthetic-office-002     ACC-SYN-2026-002 ADAP_Office_Share
run synthetic-curatorial-003 ACC-SYN-2026-003 HMWC_Curatorial_Share
run public-domain-images-004 ACC-PD-2026-004  PD_Image_Sensitivity_Set --model-profile lumen_qwen4 --allow-remote \
    --no-path-cues --exclude-glob SOURCES.md --reuse-model-outputs "$PREV"

$PY scripts/build_static_demo.py --out "$SITE" \
    --run "synthetic-desktop-001=$OUT/synthetic-desktop-001" --run "synthetic-office-002=$OUT/synthetic-office-002" \
    --run "synthetic-curatorial-003=$OUT/synthetic-curatorial-003" --run "public-domain-images-004=$OUT/public-domain-images-004"
