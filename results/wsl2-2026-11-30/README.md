# Local WSL2 validation, 30 November 2026

The same Windows workstation provided the Creative Space Studio reference and the Ubuntu 24.04.5 WSL2
execution environment. WSL2 exposed 20 logical CPUs on an Intel Core i7-12700. The NVIDIA GeForce RTX
3070 is installed on this workstation. The Project 8 executables use the CPU through Open MPI.
The build used GCC 13.3.0, Open MPI 4.1.6 and libpng 1.6.43. Open MPI reported 10 slots. Inputs and
outputs were on WSL ext4. Launches used slot mapping with CPU binding disabled.

The sequential executable ran first on 54 supplied images and eight Studio samples. MPI at 2, 4 and 8
total ranks then processed each identical batch. Every configuration produced the expected RGB PNG
filenames and dimensions and matched Studio at zero pixel differences. Six hand-calculated cases
passed independently for each configuration. Missing input, repeated paths and idle workers were also checked.

The experiments use the first 4, 16 and 48 images from the 54-input manifest. The output recipe is
960 × 640, brightness +18 and 3 × 3 box blur. Each configuration has one warmup and five measured trials.
Timing includes image I/O, work, MPI dispatch, results and STOP acknowledgments. Input preparation,
MPI setup and finalization, diagnostics and pixel checks are outside the interval.

- [Median time, speedup and throughput](summary.csv)
- [Elapsed time, completion count and decoded hash for every run](runs.csv)
- [Work and busy time for every rank](per_rank.csv)
- [Independent numerical audit](median-audit.txt)
- [Studio comparisons](studio_comparison.csv)
- [Source JPEG identities](source-inputs.csv) and [prepared RGB PNG identities](prepared-inputs.csv)

The supplied JPEGs were prepared with Pillow 13.0.0 and kept in their original folder. For commands
to reproduce the same workflow with supplied images or generated inputs, see the [project README](../../README.txt).
The historical 27 November inputs and measurements remain in [the parent directory](../).

The [independent PR #4 rerun](pr4-rerun/README.md) documents the check of Garen's original branch
and keeps its measurements separate from the report's WSL2 figures.
