"""Generate the two report figures from a benchmark summary CSV."""

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def style(ax, xlabel, ylabel):
    ax.set(xlabel=xlabel, ylabel=ylabel, ylim=(0, None))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#dae2e8", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.02), ncols=4, borderaxespad=0)


def save(fig, path):
    fig.savefig(path, dpi=240, bbox_inches="tight", pad_inches=0.10)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    with args.summary.open(newline="", encoding="utf-8") as stream:
        records = {(int(row["images"]), int(row["ranks"])): row for row in csv.DictReader(stream)}
    workloads = sorted({images for images, _ in records})
    ranks = sorted({rank for _, rank in records})
    labels = {rank: "Serial" if rank == 1 else f"{rank} ranks\n{rank - 1} workers" for rank in ranks}
    if 2 in labels:
        labels[2] = "2 ranks\n1 worker"
    colors = ["#155475", "#a54328", "#22735e", "#694c82"]
    markers = ["o", "s", "D", "^"]
    plt.rcParams.update({"font.size": 11, "axes.labelcolor": "#253342", "text.color": "#253342"})
    args.destination.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(7.0, 3.35), layout="constrained")
    for i, images in enumerate(workloads):
        times = [float(records[images, rank]["median_seconds"]) for rank in ranks]
        ax.plot(range(len(ranks)), times, color=colors[i % len(colors)], marker=markers[i % len(markers)],
                linewidth=2, label=f"{images} images")
    ax.set_xticks(range(len(ranks)), [labels[rank] for rank in ranks])
    style(ax, "Configuration", "Median batch time (s)")
    save(fig, args.destination / "time.png")

    fig, ax = plt.subplots(figsize=(7.0, 3.35), layout="constrained")
    for i, rank in enumerate(ranks):
        throughput = [float(records[images, rank]["images_per_second"]) for images in workloads]
        label = "Serial" if rank == 1 else f"{rank} ranks"
        ax.plot(workloads, throughput, color=colors[i % len(colors)], marker=markers[i % len(markers)],
                linewidth=2, linestyle=("-", "--", "-.", ":")[i % 4], label=label)
    ax.set_xticks(workloads)
    style(ax, "Batch size (images)", "Throughput (images/s)")
    save(fig, args.destination / "throughput.png")


if __name__ == "__main__":
    main()
