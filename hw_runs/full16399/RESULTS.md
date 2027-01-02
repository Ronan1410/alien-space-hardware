# Full run: all 16,399 atomized hardware papers (2 Jan 2027)

Full pipeline on the complete corpus, run in a cloud session (4 CPUs, 15 GB RAM, CPU profile):

    python run_hw_pipeline.py --workspace hw_runs/full16399 --from cluster --skip reconstruct --cutoff-year 2024

The prose write-ups were made by `.github/workflows/reconstruct.yml` with the repository's Gemini
key. Atoms are named after their most central member (no Gemini naming in the session). The
trained models are not committed. The temporal stage was rerun by hand (see below) with
`temporal_rerun.sh`.

## Corpus and atoms

- 16,399 papers, 24,598 kept ideas (about 1.5 per paper; the paper's full-text setup gets about 5).
- **836 atoms** (the 4,409-paper sample had 371; the 500-paper pilot 55).
- One idea out of 24,598 contains an LLM placeholder ("[specify mechanism, e.g. ...]"); harmless.

Stage times: cluster 35 min, coherence 17 min, availability 45 min, sample 4 min, evaluate <1 min.

## Evaluation (k = 3)

| pool | n | coherence | availability |
|---|---:|---:|---:|
| paper_match | 534 | -4.099 ± 0.364 | 0.462 ± 0.030 |
| random | 2000 | -10.063 ± 1.136 | 0.466 ± 0.026 |
| disjoint | 2000 | -10.132 ± 1.054 | 0.466 ± 0.026 |
| author_supported | 2000 | -6.396 ± 1.758 | 0.462 ± 0.030 |
| zero_support | 2000 | -10.076 ± 1.123 | 0.465 ± 0.026 |

| portfolio | atoms | eff. atoms | Vendi | rep. pairs | near-dup | coherence | availability |
|---|---:|---:|---:|---:|---:|---:|---:|
| alien | 337 | 238.8 | 227.8 | 128 | 61.0% | -5.288 | 0.407 |
| coherence_only | 410 | 309.0 | 247.3 | 83 | 40.3% | -3.836 | 0.462 |
| unavailability_only | 364 | 274.9 | 240.8 | 82 | 43.7% | -6.658 | 0.401 |
| uniform_random | 541 | 479.5 | 281.0 | 0 | 0.0% | -9.931 | 0.464 |

- **Coherence works:** real combinations -4.1 against random -10.1.
- **Availability is weak at this scale:** real, author-supported and random sets all score about
  0.46. The saved model is from epoch 1 (validation MRR 0.005 over about 35,000 authors, close to
  chance); later epochs lowered validation loss but made retrieval worse. The sample run showed
  the same decline from a much higher start (MRR 0.37 to 0.01). Retuning its training (learning
  rate, epochs, batch size, selection metric) is the obvious next step.
- Near-duplicates in the alien portfolio fell from 88% (sample) to 61%.

## Temporal test (train on papers up to 2024, test on 2025-2027)

The stage as written scores every k-set exhaustively. With 819 pre-2024 atoms that is
C(819,3) = 91.2 million triples, which ran out of memory (15 GB) and would take days on CPU.
Two tests were run instead:

**k = 3, sampled reference** (`results/temporal/`, new `--sample-candidates` option in
`generation/temporal.py`). The 69 later target triples are scored together with 3 million random
triples; the top-1,000 and top-10,000 cut-offs of the full 91.2 million are estimated from the
random sample (about rank 33 and 329 of it), so these counts are estimates.

| beta | top 10,000: all (69) | new (68) | least available new (22) |
|---:|---:|---:|---:|
| 0.0 | 5 (661x, p 2e-13) | 4 (537x) | 2 (829x) |
| 0.3 | 5 (661x) | 4 (537x) | 3 (1244x, p 2e-9) |
| 0.5 | 4 (529x) | 3 (403x) | 3 (1244x) |
| 0.7 | 0 | 0 | 0 |
| 1.0 | 0 | 0 | 0 |

At top 1,000, beta 0.0 finds 2 of 69 (p 3e-7). Hits are few but far above chance (chance is
about 0.008 hits at top 10,000).

**k = 2, exhaustive** (`results/temporal_k2/`, all 334,971 pairs, 400 later target pairs):

| beta | top 1,000: all | new (317) | least available new (105) | top 10,000: all | new | least available new |
|---:|---:|---:|---:|---:|---:|---:|
| 0.0 | 55 (46x) | 0 | 0 | 178 (15x) | 95 (10x) | 35 (11x) |
| 0.3 | 48 (40x) | 2 | 2 | 179 (15x) | 96 (10x) | 52 (17x) |
| 0.5 | 38 (32x) | 5 (5x) | 5 (16x) | 148 (12x) | 71 (7.5x) | 51 (16x) |
| 0.7 | 16 (13x) | 4 (4x) | 4 (13x) | 74 (6x) | 36 (4x) | 36 (12x) |
| 1.0 | 2 | 2 | 2 | 16 (1.3x) | 10 (1.1x) | 10 (3x) |

Reading:
- The frozen pre-2024 models recover later combinations far above chance, for both k = 2 and k = 3.
- Coherence alone (beta 0) mostly re-finds pairs that already existed (the "recurring" group).
- Adding some unavailability (beta 0.3-0.5) raises recovery of *new, least-available* later
  combinations (k = 2 top 10,000: 35 to 52; top 1,000: 0 to 5). This is the paper's central
  claim, reproduced here on hardware, though the availability model is weak.
- Unavailability alone (beta 1.0) is near chance, as expected.

## Top ideas (beta = 0.7) and write-ups

All 20 written up: `reconstructions/inference/<run-id>/seq_<rank-1>_*/reconstructed_blog.md`.

1. Photonic accelerators: optical stochastic multipliers, dataflow hierarchies, HW/SW co-optimization
2. Hybrid memory hierarchies: SRAM circuit stability and architectural flexibility
3. Modular acceleration and memory hierarchies: a HW/SW co-design methodology
4. Memory-efficient, dynamic-precision accelerators for sparse and dense linear algebra
5. Unified scheduling for resource-aware parallelism on heterogeneous multicores
6. Rapid thermal prediction and variation-aware management in 3D ICs
7. Multi-die FPGA floorplanning in high-level synthesis with graph neural networks
8. Co-optimizing multi-layer neural networks and multi-FPGA systems
9. Symmetric SpMV on RISC-V vector units and ASIPs
10. Robust in-storage computing for similarity search
11. Bit-serial HW/SW co-design for sparse tensor workloads
12. All-analog in-memory computing for DNN acceleration
13. Transient noise verification in sub-threshold circuits
14. Hardware synchronization, pipeline resilience and leakage-aware caches
15. Functional software to predictable FPGA accelerators via variable-precision bit-serial dataflow
16. Processing-in-memory hardware, simulation and scheduling for neural network training
17. Reconfigurable multi-precision arithmetic
18. Memory-centric architectures for graph processing
19. Spatial-tiled systolic arrays for mixed-precision compute
20. Large-window out-of-order execution, dynamic SCL decoding and in-memory computing
