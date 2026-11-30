#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

temporary=$(mktemp -d)
trap 'rm -r -- "$temporary"' EXIT
launcher=(mpirun --map-by slot --bind-to none)
if (( EUID == 0 )); then launcher+=(--allow-run-as-root); fi

make -j
python3 tools/prepare.py "$temporary/input" --sizes 4
manifest="$temporary/input/batch-4.txt"
./build/sequential "$manifest" "$temporary/serial" 161 103 18
for ranks in 2 4 8; do
    "${launcher[@]}" -np "$ranks" ./build/distributed "$manifest" "$temporary/mpi$ranks" 161 103 18
    python3 tools/verify.py "$temporary/serial" "$temporary/mpi$ranks" 4 161 103
done

# Two entries for the same file are separate jobs. A missing job leaves its ID vacant.
printf '%s\n' images/input-001.png missing.png images/input-001.png > "$temporary/input/fail.txt"

check_partial() {
    local ranks=$1 status=0
    shift
    local output="$temporary/partial$ranks" log="$temporary/fail$ranks.log"
    "$@" "$temporary/input/fail.txt" "$output" 1 1 -255 > "$log" 2>&1 || status=$?
    if [[ "$status" != 1 ]]; then
        cat "$log" >&2
        return 1
    fi
    grep -qF 'Job 2 ' "$log"
    grep -qF "jobs=3 completed=2 ranks=$ranks" "$log"
}

check_partial 1 ./build/sequential
check_partial 4 "${launcher[@]}" -np 4 ./build/distributed
python3 - "$temporary/partial1" "$temporary/partial4" <<'PY'
from pathlib import Path
import sys
from PIL import Image

expected = {"job-00001.png", "job-00003.png"}
for folder in map(Path, sys.argv[1:]):
    assert {file.name for file in folder.iterdir()} == expected, folder
    for filename in sorted(expected):
        with Image.open(folder / filename) as image:
            assert image.mode == "RGB" and image.size == (1, 1), filename
            assert image.getpixel((0, 0)) == (0, 0, 0), filename
PY
printf 'PASS: both programs reported job 2 missing, returned exit 1 and saved two distinct black RGB outputs\n'
