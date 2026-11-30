# PixelDispatch

CSC447 Project 08 distributes complete poster-processing jobs using the C API from Open MPI. The sequential and distributed executables run the same C17 resize, brightness, and box-blur pipeline and produce one RGB PNG per job.

This repository contains the source, build files, benchmark tools, and measured results. The complete setup and reproduction commands are in [README.txt](README.txt).

## Quick check on Linux or WSL2

```bash
sudo apt install build-essential openmpi-bin libopenmpi-dev libpng-dev python3-pil
make -j
demo=$(mktemp -d)
python3 tools/prepare.py "$demo/input" --sizes 4
./build/sequential "$demo/input/batch-4.txt" "$demo/seq" 161 103 18
mpirun --map-by slot --bind-to none -np 4 ./build/distributed "$demo/input/batch-4.txt" "$demo/mpi4" 161 103 18
python3 tools/verify.py "$demo/seq" "$demo/mpi4" 4 161 103
```

Rank 0 sends jobs and collects results. The other ranks read shared input files, process one image at a time, and save to a shared output directory. Four total ranks give three image workers. Each return carries a job ID and status, and rank 0 checks both before assigning more work.

![Sequential and MPI processing flow, including dispatch, results, and worker shutdown](docs/mpi-design.png)

Figure 1. MPI transfers job descriptions. Workers read and write the shared filesystem directly.

## Automated checks

[GitHub Actions](https://github.com/mhmmdtuka704-blip/CSC447-Distributed-Image-Processing/actions/workflows/verify.yml)
builds both programs on pushes and pull
requests. It checks exact RGB output at 2, 4 and 8 MPI ranks, tests idle workers and bad inputs,
and recalculates recorded benchmark summaries. CI permits more ranks than CPU slots to exercise
the eight-rank configuration. Performance measurements come from the documented WSL2 runs.

## Results

The 30 November 2026 WSL2 rerun on an Intel Core i7-12700 measured a 48-image median of
**6.963 s sequential** and **1.185 s with eight MPI ranks**
(5.88× speedup, 40.5 images/s). Serial and MPI at 2, 4 and
8 ranks each processed all 54 supplied images and the eight Studio samples, with exact decoded RGB agreement.
Every benchmark output also matched the sequential baseline.

### Output checks

| Comparison | Inputs / settings | Result |
| --- | --- | --- |
| Serial vs MPI | 54 supplied images, 960 × 640 | Exact at 2, 4 and 8 ranks |
| Both vs Studio | 54 supplied images, 960 × 640 | Exact for serial and every rank count |
| Both vs Studio | 8 Studio samples, 113 × 77 | Exact for serial and every rank count |
| Generated and hand-computed | 4-image demo, six pixel cases per configuration, missing and duplicate paths | Exact outputs and expected failures |

### Sequential and MPI timings

Each configuration had one warmup and five measured trials. Speedup divides the sequential median
by the configuration median. Throughput divides completed images by the configuration median.

| Images | Ranks / workers | Median (s) | Speedup | Images/s |
| ---: | --- | ---: | ---: | ---: |
| 4 | Serial | 0.552 | 1.00× | 7.2 |
| 4 | 2 / 1 | 0.567 | 0.97× | 7.1 |
| 4 | 4 / 3 | 0.258 | 2.14× | 15.5 |
| 4 | 8 / 7 | 0.180 | 3.07× | 22.2 |
| 16 | Serial | 2.313 | 1.00× | 6.9 |
| 16 | 2 / 1 | 2.311 | 1.00× | 6.9 |
| 16 | 4 / 3 | 0.853 | 2.71× | 18.7 |
| 16 | 8 / 7 | 0.470 | 4.92× | 34.0 |
| 48 | Serial | 6.963 | 1.00× | 6.9 |
| 48 | 2 / 1 | 6.933 | 1.00× | 6.9 |
| 48 | 4 / 3 | 2.460 | 2.83× | 19.5 |
| 48 | 8 / 7 | 1.185 | 5.88× | 40.5 |

Table 1. Fresh results on supplied images, with one completed RGB PNG per job.

![WSL2 median processing time by MPI rank count](results/wsl2-2026-11-30/time.png)

Figure 2. Median batch time by execution configuration. Lower is faster.

![WSL2 throughput by workload size](results/wsl2-2026-11-30/throughput.png)

Figure 3. Completed output images per second by batch size.

### Measured work per rank

| Rank | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Jobs | 0 | 7 | 7 | 7 | 7 | 7 | 6 | 7 |
| Busy (s) | 0.000 | 1.036 | 1.106 | 1.101 | 1.185 | 1.120 | 1.053 | 1.123 |

Table 2. The median 48-image, eight-rank trial (run 3). Busy time adds each rank's load, process
and save intervals. Rank 0 coordinates and has zero image work.

See the [WSL2 measurements and setup](results/wsl2-2026-11-30/README.md).
