"""Check MPI worker accounting, per-job failures and clean worker shutdown.

Scenario 1: one image with 8 total ranks. Rank 0 completes nothing, exactly
one worker completes the job and the other six workers receive STOP straight
away and still report back.

Scenario 2: a valid PNG, a missing file, an invalid PNG and a second valid PNG.
The failed jobs are reported, only job-00001.png and job-00004.png exist, the
saved pixels match the sequential program, and the rank totals add up to two
completed and two failed jobs.

Every mpirun has a timeout. If a worker never reaches STOP or rank 0 never
receives STOPPED, the run is killed and the check fails instead of hanging.
"""

import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DISTRIBUTED = ROOT / "build/distributed"
SEQUENTIAL = ROOT / "build/sequential"
RECIPE = ("161", "103", "18")
TIMEOUT = 60


def launcher(ranks):
    # Same Open MPI options as tools/smoke.sh and tools/benchmark.py.
    command = ["mpirun", "--map-by", "slot", "--bind-to", "none"]
    if os.geteuid() == 0:
        command.append("--allow-run-as-root")
    return command + ["-np", str(ranks)]


def run(command):
    print("$ " + " ".join(command), flush=True)
    # A new session lets a timeout kill mpirun and every rank it started.
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        # SIGTERM lets mpirun stop the ranks it launched. They run in their own
        # process groups, so SIGKILL to mpirun's group alone would leave them behind.
        process.terminate()
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
        raise AssertionError(f"timed out after {TIMEOUT} s, so a worker or rank 0 did not shut down\n"
                             f"{stdout}{stderr}")
    print(stdout + stderr, end="", flush=True)
    return process.returncode, stdout, stderr


def fields(line):
    return {key: value for key, value in (item.split("=", 1) for item in line.split() if "=" in item)}


def parse_report(stdout, ranks):
    totals = [fields(line) for line in stdout.splitlines() if line.startswith("batch ")]
    rows = [fields(line) for line in stdout.splitlines() if line.startswith("rank=")]
    check(len(totals) == 1, f"expected one batch line, got {len(totals)}")
    check([int(row["rank"]) for row in rows] == list(range(ranks)),
          f"expected rank lines 0..{ranks - 1}, got {[row['rank'] for row in rows]}")
    for row in rows:
        row["completed"], row["failed"] = int(row["completed"]), int(row["failed"])
    return totals[0], rows


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def write_png(path, width, height, seed):
    pixels = bytes((3 * x + 7 * y + seed) % 256 for y in range(height) for x in range(width) for _ in range(3))
    Image.frombytes("RGB", (width, height), pixels).save(path)


def single_image(folder):
    print("\n== Scenario 1: one image, 8 total ranks ==", flush=True)
    write_png(folder / "only.png", 140, 90, 11)
    (folder / "one.txt").write_text("only.png\n", encoding="utf-8")
    code, stdout, _ = run([*launcher(8), str(DISTRIBUTED), str(folder / "one.txt"), str(folder / "one-out"), *RECIPE])
    check(code == 0, f"expected exit status 0, got {code}")
    totals, rows = parse_report(stdout, 8)
    check(totals["jobs"] == "1" and totals["completed"] == "1", f"unexpected batch line {totals}")
    check(rows[0]["completed"] == 0 and rows[0]["failed"] == 0, f"rank 0 should process nothing: {rows[0]}")
    workers = rows[1:]
    busy = [row for row in workers if row["completed"] == 1]
    idle = [row for row in workers if row["completed"] == 0]
    check(len(busy) == 1 and len(idle) == 6, f"expected 1 busy and 6 idle workers: {workers}")
    check(all(row["failed"] == 0 for row in workers), f"no worker should fail: {workers}")
    check(sorted(path.name for path in (folder / "one-out").iterdir()) == ["job-00001.png"],
          "expected exactly job-00001.png")
    print(f"PASS: rank 0 completed 0, rank {busy[0]['rank']} completed the job, "
          f"6 idle workers completed 0, exit status 0", flush=True)


def mixed_failures(folder):
    print("\n== Scenario 2: valid, missing, invalid, valid with 4 total ranks ==", flush=True)
    write_png(folder / "first.png", 120, 80, 3)
    write_png(folder / "second.png", 97, 133, 200)
    (folder / "broken.png").write_bytes(b"this is not a PNG file\n")
    (folder / "mixed.txt").write_text("first.png\nmissing.png\nbroken.png\nsecond.png\n", encoding="utf-8")
    manifest = str(folder / "mixed.txt")

    code, stdout, stderr = run([*launcher(4), str(DISTRIBUTED), manifest, str(folder / "mixed-mpi"), *RECIPE])
    check(code == 1, f"expected exit status 1, got {code}")
    for job, name in ((2, "missing.png"), (3, "broken.png")):
        check(any(line.startswith(f"Job {job} (") and name in line and "could not load PNG" in line
                  for line in stderr.splitlines()), f"stderr does not report failed job {job} ({name})")
    for job in (1, 4):
        check(not any(line.startswith(f"Job {job} (") for line in stderr.splitlines()),
              f"job {job} should not be reported as failed")
    totals, rows = parse_report(stdout, 4)
    check(totals["jobs"] == "4" and totals["completed"] == "2", f"unexpected batch line {totals}")
    check(rows[0]["completed"] == 0 and rows[0]["failed"] == 0, f"rank 0 should process nothing: {rows[0]}")
    completed = sum(row["completed"] for row in rows)
    failed = sum(row["failed"] for row in rows)
    check((completed, failed) == (2, 2), f"rank totals are {completed} completed and {failed} failed")
    saved = sorted(path.name for path in (folder / "mixed-mpi").iterdir())
    check(saved == ["job-00001.png", "job-00004.png"], f"unexpected output files {saved}")

    code, _, _ = run([str(SEQUENTIAL), manifest, str(folder / "mixed-seq"), *RECIPE])
    check(code == 1, f"sequential run should also exit 1, got {code}")
    for name in saved:
        with Image.open(folder / "mixed-seq" / name) as expected, Image.open(folder / "mixed-mpi" / name) as actual:
            check(actual.mode == "RGB" and actual.size == (161, 103), f"{name}: got {actual.mode} {actual.size}")
            check(expected.tobytes() == actual.tobytes(), f"{name}: RGB pixels differ from sequential output")
    with Image.open(folder / "mixed-mpi/job-00001.png") as one, Image.open(folder / "mixed-mpi/job-00004.png") as four:
        check(one.tobytes() != four.tobytes(), "jobs 1 and 4 used different inputs but match, so IDs are mixed up")
    print(f"PASS: exit status 1, failed IDs 2 and 3 reported, exactly job-00001.png and job-00004.png saved, "
          f"both match sequential, ranks total {completed} completed and {failed} failed", flush=True)


def main():
    for program in (DISTRIBUTED, SEQUENTIAL):
        if not os.access(program, os.X_OK):
            sys.exit(f"FAIL: {program} is missing. Run make -j first.")
    try:
        with tempfile.TemporaryDirectory(prefix="pixel-workers-") as directory:
            single_image(Path(directory))
            mixed_failures(Path(directory))
    except AssertionError as error:
        sys.exit(f"FAIL: {error}")
    print("\nPASS: MPI worker checks")


if __name__ == "__main__":
    main()
