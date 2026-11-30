"""Check a benchmark results folder without changing it.

Usage: python3 tools/check_benchmark_results.py RESULTS_DIRECTORY

The folder must hold the runs.csv, per_rank.csv and summary.csv files that
tools/benchmark.py writes. The checker reports every problem it finds with the
workload (images), rank count and field involved, then exits with status 1.
"""

import argparse
import ast
import csv
import math
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

RUNS_HEADER = ("images", "ranks", "run", "seconds", "completed", "rgb_channels_checked", "decoded_sha256")
PER_RANK_HEADER = ("images", "ranks", "run", "rank", "completed", "failed", "busy_seconds")
SUMMARY_HEADER = ("images", "ranks", "workers", "median_seconds", "min_seconds", "max_seconds",
                  "speedup", "images_per_second")
SHA256 = re.compile(r"[0-9a-f]{64}")


def configurations():
    """Read the rank counts from benchmark.py so the two files can't drift apart."""
    tree = ast.parse((Path(__file__).resolve().parent / "benchmark.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "CONFIGURATIONS" for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise RuntimeError("CONFIGURATIONS not found in tools/benchmark.py")


class Report:
    def __init__(self):
        self.errors = []

    def fail(self, where, field, message):
        self.errors.append(f"FAIL {where} field={field}: {message}")


def location(source, images=None, ranks=None, run=None, rank=None):
    parts = [source]
    for name, value in (("images", images), ("ranks", ranks), ("run", run), ("rank", rank)):
        if value is not None:
            parts.append(f"{name}={value}")
    return " ".join(parts)


def read_table(folder, name, header, report):
    path = folder / name
    try:
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.reader(stream)
            found = tuple(next(reader, ()))
            if found != header:
                report.fail(name, "header", f"expected {','.join(header)}, found {','.join(found) or 'nothing'}")
                return None
            rows = []
            for line_number, values in enumerate(reader, start=2):
                if len(values) != len(header):
                    report.fail(f"{name} line={line_number}", "columns",
                                f"expected {len(header)} values, found {len(values)}")
                    continue
                rows.append((line_number, dict(zip(header, values))))
            return rows
    except OSError as error:
        report.fail(name, "file", str(error))
        return None


def integer(text, where, field, report, minimum=0):
    try:
        value = int(text)
    except ValueError:
        report.fail(where, field, f"{text!r} is not an integer")
        return None
    if value < minimum:
        report.fail(where, field, f"{value} is below {minimum}")
        return None
    return value


def number(text, where, field, report, positive):
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or (value <= 0 if positive else value < 0):
        report.fail(where, field, f"{text!r} is not a finite {'positive' if positive else 'nonnegative'} number")
        return None
    return value


def decimals(text):
    return len(text.split(".", 1)[1]) if "." in text else 0


def matches(printed, expected):
    """True if a printed value equals the recomputed value at the CSV's printed precision."""
    value = float(printed)
    tolerance = 0.5 * 10 ** -decimals(printed) + 1e-12 * max(1.0, abs(expected))
    return math.isfinite(value) and abs(value - expected) <= tolerance


def load_runs(folder, report):
    """Return {(images, ranks, run): row} for the first copy of each run record."""
    runs = {}
    for line, row in read_table(folder, "runs.csv", RUNS_HEADER, report) or ():
        where = f"runs.csv line={line}"
        images = integer(row["images"], where, "images", report, 1)
        ranks = integer(row["ranks"], where, "ranks", report, 1)
        run = integer(row["run"], where, "run", report, 0)
        if None in (images, ranks, run):
            continue
        where = location("runs.csv", images, ranks, run)
        key = images, ranks, run
        if key in runs:
            report.fail(where, "run", f"duplicate run record (lines {runs[key]['line']} and {line})")
            continue
        record = dict(line=line, seconds=number(row["seconds"], where, "seconds", report, positive=True),
                      completed=integer(row["completed"], where, "completed", report),
                      channels=integer(row["rgb_channels_checked"], where, "rgb_channels_checked", report, 1),
                      digest=row["decoded_sha256"])
        if not SHA256.fullmatch(record["digest"]):
            report.fail(where, "decoded_sha256", f"{record['digest']!r} is not a SHA-256 hex digest")
        runs[key] = record
    return runs


def check_run_grid(runs, expected_ranks, report):
    """Every workload needs every rank count, each with the warmup and the same measured runs."""
    if not runs:
        report.fail("runs.csv", "run", "no run records")
        return []
    workloads = sorted({images for images, _, _ in runs})
    last = max(run for _, _, run in runs)
    if last < 1:
        report.fail("runs.csv", "run", "only warmup runs (run 0) were found; no measured runs")
    for images, ranks, _ in sorted({(i, p, 0) for i, p, _ in runs}):
        if ranks not in expected_ranks:
            report.fail(location("runs.csv", images, ranks), "ranks",
                        f"rank count not in benchmark CONFIGURATIONS {expected_ranks}")
    for images in workloads:
        for ranks in expected_ranks:
            present = {run for i, p, run in runs if (i, p) == (images, ranks)}
            if not present:
                report.fail(location("runs.csv", images, ranks), "ranks", "no runs for this configuration")
                continue
            missing = sorted(set(range(last + 1)) - present)
            if missing:
                labels = ", ".join("0 (warmup)" if run == 0 else str(run) for run in missing)
                report.fail(location("runs.csv", images, ranks), "run", f"missing run(s) {labels} of 0-{last}")
    return workloads


def check_runs(runs, workloads, report):
    for (images, ranks, run), record in sorted(runs.items()):
        where = location("runs.csv", images, ranks, run)
        if record["completed"] is not None and record["completed"] != images:
            report.fail(where, "completed", f"{record['completed']} completed, batch size is {images}")
        channels = record["channels"]
        if channels is not None and channels % (3 * images):
            report.fail(where, "rgb_channels_checked", f"{channels} is not a multiple of 3 x {images} images")

    # The benchmark compares every run, warmups included, with the serial warmup output.
    for images in workloads:
        cases = {key: record for key, record in runs.items() if key[0] == images}
        for field, label in (("digest", "decoded_sha256"), ("channels", "rgb_channels_checked")):
            reference_key = (images, 1, 0) if (images, 1, 0) in cases else min(cases)
            reference = cases[reference_key][field]
            for (_, ranks, run), record in sorted(cases.items()):
                if record[field] is not None and reference is not None and record[field] != reference:
                    report.fail(location("runs.csv", images, ranks, run), label,
                                f"{record[field]} differs from {reference} "
                                f"(ranks={reference_key[1]} run={reference_key[2]})")


def check_per_rank(folder, runs, report):
    table = read_table(folder, "per_rank.csv", PER_RANK_HEADER, report)
    if table is None:
        return
    groups = defaultdict(dict)
    for line, row in table:
        where = f"per_rank.csv line={line}"
        key = tuple(integer(row[name], where, name, report, minimum) for name, minimum in
                    (("images", 1), ("ranks", 1), ("run", 0), ("rank", 0)))
        if None in key:
            continue
        images, ranks, run, rank = key
        where = location("per_rank.csv", images, ranks, run, rank)
        if rank in groups[images, ranks, run]:
            report.fail(where, "rank", f"duplicate rank record (lines {groups[images, ranks, run][rank]['line']} "
                                       f"and {line})")
            continue
        groups[images, ranks, run][rank] = dict(
            line=line,
            completed=integer(row["completed"], where, "completed", report),
            failed=integer(row["failed"], where, "failed", report),
            busy=number(row["busy_seconds"], where, "busy_seconds", report, positive=False))

    for key in sorted(set(groups) - set(runs)):
        report.fail(location("per_rank.csv", *key), "run", "per-rank records without a matching runs.csv record")
    for key in sorted(runs):
        images, ranks, run = key
        where = location("per_rank.csv", images, ranks, run)
        ranks_seen = groups.get(key, {})
        if not ranks_seen:
            report.fail(where, "rank", "no per-rank records for this run")
            continue
        if sorted(ranks_seen) != list(range(ranks)):
            report.fail(where, "rank", f"expected rank IDs 0-{ranks - 1}, found {sorted(ranks_seen)}")
        counts = [row["completed"] for row in ranks_seen.values()]
        if None not in counts and sum(counts) != images:
            report.fail(where, "completed", f"rank completions sum to {sum(counts)}, batch size is {images}")
        for rank, row in sorted(ranks_seen.items()):
            if row["failed"]:
                report.fail(location("per_rank.csv", images, ranks, run, rank), "failed",
                            f"{row['failed']} failed jobs")
        coordinator = ranks_seen.get(0)
        if ranks > 1 and coordinator and coordinator["completed"]:
            report.fail(location("per_rank.csv", images, ranks, run, 0), "completed",
                        f"rank 0 coordinates MPI runs but completed {coordinator['completed']} images")


def check_summary(folder, runs, workloads, expected_ranks, report):
    measured = defaultdict(list)
    completed = defaultdict(set)
    for (images, ranks, run), record in runs.items():
        if run > 0 and record["seconds"] is not None:
            measured[images, ranks].append(record["seconds"])
            completed[images, ranks].add(record["completed"])
    stats = {case: (statistics.median(samples), min(samples), max(samples)) for case, samples in measured.items()}

    table = read_table(folder, "summary.csv", SUMMARY_HEADER, report)
    if table is None:
        return
    rows = {}
    for line, row in table:
        where = f"summary.csv line={line}"
        images = integer(row["images"], where, "images", report, 1)
        ranks = integer(row["ranks"], where, "ranks", report, 1)
        if None in (images, ranks):
            continue
        if (images, ranks) in rows:
            report.fail(location("summary.csv", images, ranks), "ranks",
                        f"duplicate summary row (lines {rows[images, ranks]['line']} and {line})")
            continue
        rows[images, ranks] = dict(row, line=line)

    expected_cases = {(images, ranks) for images in workloads for ranks in expected_ranks} | set(stats)
    for case in sorted(expected_cases - set(rows)):
        report.fail(location("summary.csv", *case), "ranks", "missing summary row")
    for case in sorted(set(rows) - expected_cases):
        report.fail(location("summary.csv", *case), "ranks", "summary row without measured runs")

    for (images, ranks), row in sorted(rows.items()):
        where = location("summary.csv", images, ranks)
        if row["workers"] != str(max(1, ranks - 1)):
            report.fail(where, "workers", f"{row['workers']} printed, expected {max(1, ranks - 1)}")
        if (images, ranks) not in stats:
            continue
        median, low, high = stats[images, ranks]
        recomputed = dict(median_seconds=median, min_seconds=low, max_seconds=high)
        done = completed[images, ranks]
        if len(done) == 1 and None not in done:
            recomputed["images_per_second"] = done.pop() / median
        else:
            report.fail(where, "images_per_second",
                        f"measured runs disagree on completed images: {sorted(done, key=str)}")
        if (images, 1) in stats:
            recomputed["speedup"] = stats[images, 1][0] / median
        else:
            report.fail(where, "speedup", "no measured sequential (ranks=1) runs for this workload")
        for field, value in recomputed.items():
            try:
                ok = matches(row[field], value)
            except ValueError:
                ok = False
            if not ok:
                shown = max(decimals(row[field]), 9) + 3
                report.fail(where, field, f"{row[field]} printed, recomputed {value:.{shown}f} from measured runs")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", type=Path, metavar="RESULTS_DIRECTORY")
    args = parser.parse_args()
    if not args.results.is_dir():
        parser.exit(1, f"FAIL {args.results} field=directory: not a directory\n")

    expected_ranks = configurations()
    report = Report()
    runs = load_runs(args.results, report)
    workloads = check_run_grid(runs, expected_ranks, report)
    check_runs(runs, workloads, report)
    check_per_rank(args.results, runs, report)
    check_summary(args.results, runs, workloads, expected_ranks, report)

    if report.errors:
        print("\n".join(report.errors))
        print(f"{len(report.errors)} problem(s) found in {args.results}", file=sys.stderr)
        sys.exit(1)
    measured = sum(1 for _, _, run in runs if run > 0)
    print(f"PASS: {args.results}")
    print(f"  workloads {', '.join(map(str, workloads))} images x ranks {', '.join(map(str, expected_ranks))}")
    print(f"  {len(runs)} run records ({len(runs) - measured} warmups, {measured} measured), "
          f"per-rank counts complete, rank 0 processed zero images in MPI runs")
    print("  summary medians, min, max, speedup and throughput match the measured runs at printed precision")
    print("  decoded output hashes agree across serial and MPI runs for each workload")


if __name__ == "__main__":
    main()
