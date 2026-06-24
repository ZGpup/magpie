#!/usr/bin/env bash
# Task 3: run the jagua-rs `lbf` binary on one of its OWN bundled example instances to
# confirm the toolchain and the confirmed I/O format. Defaults to a BPP instance.
set -euo pipefail

INSTANCE="${1:-${MAGPIE_LBF_ASSETS:-/opt/jagua-rs/assets}/baldacci1.json}"
OUT="$(mktemp -d)"

echo "lbf binary : $(command -v lbf)"
echo "instance   : ${INSTANCE}"
lbf -i "${INSTANCE}" -s "${OUT}" -p bpp -l info

STEM="$(basename "${INSTANCE%.json}")"
python - "${OUT}/sol_${STEM}.json" <<'PY'
import json, sys
sol = json.load(open(sys.argv[1]))["solution"]
print(
    f"OK lbf — density={sol['density']:.4f} "
    f"run_time_sec={sol['run_time_sec']} sheets={len(sol['layouts'])} "
    f"placed={sum(len(l['placed_items']) for l in sol['layouts'])}"
)
PY
