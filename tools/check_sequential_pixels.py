#!/usr/bin/env python3
"""Check either PixelDispatch executable against independently calculated pixels."""

import argparse
from pathlib import Path
import math
import os
import subprocess
import tempfile

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


def source_index(position, source_size, target_size):
    """Match nearest-integer pixel-centre sampling, independently of the C code."""
    centre = (position + 0.5) * source_size / target_size - 0.5
    nearest = math.floor(centre + 0.5) if centre >= 0 else math.ceil(centre - 0.5)
    return min(max(nearest, 0), source_size - 1)


def expected_pixels(source, target_width, target_height, brightness):
    """Calculate resize, brightness clipping, and edge-repeating 3x3 blur."""
    source_width, source_height = source.size
    resized = []
    for y in range(target_height):
        sy = source_index(y, source_height, target_height)
        for x in range(target_width):
            sx = source_index(x, source_width, target_width)
            pixel = source.getpixel((sx, sy))
            resized.append(tuple(min(255, max(0, channel + brightness))
                                 for channel in pixel))

    result = []
    for y in range(target_height):
        for x in range(target_width):
            channels = []
            for channel in range(3):
                total = 0
                for dy in (-1, 0, 1):
                    yy = min(max(y + dy, 0), target_height - 1)
                    for dx in (-1, 0, 1):
                        xx = min(max(x + dx, 0), target_width - 1)
                        total += resized[yy * target_width + xx][channel]
                channels.append((total + 4) // 9)
            result.append(tuple(channels))
    return result


def run_case(command, root, name, images, width, height, brightness):
    input_dir = root / name / "input"
    output_dir = root / name / "output"
    input_dir.mkdir(parents=True)
    manifest = input_dir / "batch.txt"

    names = []
    for filename, image in images:
        image.save(input_dir / filename, format="PNG")
        names.append(filename)
    manifest.write_text("".join(filename + "\n" for filename in names),
                        encoding="utf-8")

    completed = subprocess.run(
        [*command, str(manifest), str(output_dir),
         str(width), str(height), str(brightness)],
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=60,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"{name}: {command[-1]} exited {completed.returncode}\n{completed.stdout}"
        )

    for job_id, (_, source) in enumerate(images, start=1):
        output_path = output_dir / f"job-{job_id:05d}.png"
        if not output_path.is_file():
            raise AssertionError(f"{name}: missing {output_path.name}")
        with Image.open(output_path) as output:
            if output.format != "PNG":
                raise AssertionError(f"{output_path.name}: expected PNG")
            if output.mode != "RGB":
                raise AssertionError(
                    f"{output_path.name}: expected RGB, got {output.mode}"
                )
            if output.size != (width, height):
                raise AssertionError(
                    f"{output_path.name}: expected {(width, height)}, got {output.size}"
                )
            actual = list(output.getdata())

        expected = expected_pixels(source, width, height, brightness)
        if actual != expected:
            mismatch = next(i for i, (got, want) in enumerate(zip(actual, expected))
                            if got != want)
            x, y = mismatch % width, mismatch // width
            raise AssertionError(
                f"{name}/{output_path.name}: pixel ({x}, {y}) "
                f"expected {expected[mismatch]}, got {actual[mismatch]}"
            )

    expected_names = {f"job-{i:05d}.png" for i in range(1, len(images) + 1)}
    actual_names = {path.name for path in output_dir.iterdir()}
    if actual_names != expected_names:
        raise AssertionError(
            f"{name}: expected files {sorted(expected_names)}, "
            f"got {sorted(actual_names)}"
        )


def make_image(size, pixels):
    image = Image.new("RGB", size)
    image.putdata(pixels)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mpi-ranks", type=int, help="run the same cases with this many total MPI ranks")
    args = parser.parse_args()
    if args.mpi_ranks is not None and args.mpi_ranks < 2:
        parser.error("--mpi-ranks must be at least 2")
    program = ROOT / "build" / ("sequential" if args.mpi_ranks is None else "distributed")
    if not program.is_file():
        parser.error(f"{program.relative_to(ROOT)} not found; run make -j first")
    command = [str(program)]
    label = "sequential"
    if args.mpi_ranks is not None:
        launcher = ["mpirun", "--map-by", "slot", "--bind-to", "none"]
        if os.geteuid() == 0:
            launcher.append("--allow-run-as-root")
        command = [*launcher, "-np", str(args.mpi_ranks), *command]
        label = f"MPI ({args.mpi_ranks} ranks)"

    # Unequal channel values and a non-symmetric layout make coordinate swaps visible.
    asymmetric = make_image((3, 2), [
        (250, 10, 30), (20, 240, 60), (70, 80, 230),
        (5, 100, 250), (180, 15, 90), (40, 200, 120),
    ])
    blur_source = make_image((3, 3), [
        (0, 10, 20), (30, 40, 50), (60, 70, 80),
        (90, 100, 110), (120, 130, 140), (150, 160, 170),
        (180, 190, 200), (210, 220, 230), (240, 250, 255),
    ])
    thin_vertical = make_image((1, 3), [
        (0, 30, 90), (120, 150, 180), (240, 210, 60),
    ])
    thin_horizontal = make_image((3, 1), [
        (10, 100, 250), (80, 160, 40), (230, 20, 130),
    ])

    with tempfile.TemporaryDirectory(prefix="pixeldispatch-check-") as temporary:
        root = Path(temporary)

        run_case(command, root, "resize", [("asymmetric.png", asymmetric)],
                 2, 3, 0)
        run_case(command, root, "brighten", [("asymmetric.png", asymmetric)],
                 3, 2, 50)
        run_case(command, root, "darken", [("asymmetric.png", asymmetric)],
                 3, 2, -50)
        run_case(command, root, "blur-3x3", [("blur.png", blur_source)],
                 3, 3, 0)
        run_case(command, root, "thin-vertical", [("vertical.png", thin_vertical)],
                 1, 3, 0)
        run_case(command, root, "thin-horizontal", [("horizontal.png", thin_horizontal)],
                 3, 1, 0)

    # The top-left 3x3 blur repeats the top and left edge pixels. This explicit
    # example is useful when explaining the recipe in the report/demo.
    corner = expected_pixels(blur_source, 3, 3, 0)[0]
    if corner != (40, 50, 60):
        raise AssertionError(f"corner example changed: expected (40, 50, 60), got {corner}")
    print(f"PASS: 6 {label} cases; all output pixels, RGB modes, dimensions, and job filenames verified")
    print(f"Corner example (blur-3x3, output (0, 0)): {corner}")


if __name__ == "__main__":
    main()
