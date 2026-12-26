# Sample run: 4,409 atomized hardware papers (26 Dec 2026)

Interim run of the full pipeline on the papers atomized so far (of 16,399), done in a cloud
session while GitHub Actions keeps atomizing the rest. Command:

    python run_hw_pipeline.py --workspace hw_runs/sample4400 --from cluster --skip reconstruct \
        --allow-partial --cutoff-year 2014

CPU profile. The prose write-ups were made separately by `.github/workflows/reconstruct.yml`
with the repository's Gemini key. Without a key in the session, atoms are named after their most
central member rather than by Gemini. The trained models (175 MB) are not committed.

## Corpus and atoms

- 4,409 papers, 6,270 kept ideas (about 1.4 per paper; the paper's full-text setup gets about 5).
- **371 atoms** (the 500-paper pilot had 55).
- Most papers map to one or two atoms; few map to three or more.

## Evaluation (k = 3)

| pool | n | coherence | availability |
|---|---:|---:|---:|
| paper_match | 64 | -3.608 ± 0.310 | 0.302 ± 0.046 |
| random | 2000 | -8.816 ± 0.766 | 0.282 ± 0.031 |
| disjoint | 2000 | -8.880 ± 0.695 | 0.281 ± 0.032 |
| author_supported | 2000 | -5.963 ± 1.903 | 0.309 ± 0.045 |
| zero_support | 2000 | -8.847 ± 0.755 | 0.281 ± 0.031 |

| portfolio | atoms | eff. atoms | Vendi | rep. pairs | near-dup | coherence | availability |
|---|---:|---:|---:|---:|---:|---:|---:|
| alien | 176 | 103.9 | 165.0 | 283 | 88.3% | -5.646 | 0.229 |
| coherence_only | 143 | 91.8 | 143.6 | 428 | 97.7% | -4.277 | 0.296 |
| unavailability_only | 248 | 164.7 | 203.2 | 147 | 62.0% | -7.226 | 0.217 |
| uniform_random | 336 | 294.5 | 261.5 | 4 | 2.7% | -8.799 | 0.281 |

- Coherence clearly separates real combinations (-3.6) from random ones (-8.8).
- Availability separates them only slightly (0.30-0.31 for real or author-supported, 0.28 random).
- The alien portfolio is less available than coherence-only (0.229 vs 0.296) at a coherence cost,
  as intended; it still repeats atoms a lot (88% near-duplicates).

Full table: `results/eval/evaluation.md`.

## Temporal test (cutoff 2014): not informative yet

Only **2** post-2014 papers produced a 3-atom target (`results/temporal/targets.json`), so the
recovery numbers (0 hits everywhere, p = 1.0) mean nothing. Of the post-2014 papers, 432 mapped
onto the frozen pre-2014 atoms at all, and 373 of those got only one atom, 57 two, and 2 three. The
cause is the one above: abstracts yield too few ideas per paper. More papers will help a little;
running the test with k = 2, or atomizing full text, would help more.

## Top ideas (beta = 0.7) and write-ups

19 of the top 20 were written up (rank 12, `seq_11`, failed):
`reconstructions/inference/db72cc100d3bc4c5/seq_<rank-1>_*/reconstructed_blog.md`.

1. Co-designing on-chip communication: tailored crossbars, contention-aware routing, asymmetric coherence
2. Sparse RNN accelerators with specialized arithmetic and domain-wall memory
3. Shared-memory multiprocessors via traffic-aware interconnects and token-based coherence
4. Bufferless, congestion-aware on-chip routing
5. Timing analysis for multicore platforms with symmetric modeling and virtualized monitoring
6. Workload-aware heterogeneous systems: dynamic interconnect and memory optimization
7. Energy-performance trade-offs via compositional schedulability and non-clairvoyant mapping
8. Memory subsystem co-optimization: token coherence, predictive prefetching, compositional allocation
9. Predictable multicore systems: symmetric timing analysis and resource-aware scheduling
10. The self-optimizing many-core system: a cross-layer methodology
11. Holistic on-chip communication: interconnect design, adaptive routing, cache coherence
13. In-order pipelines: miss tolerance, register management, interconnect optimization
14. Memory-bound multilevel parallel workloads: integrated compiler and runtime
15. Memory hierarchy: reliability and efficiency
16. High-performance binary translation and scalable resource management
17. Co-designed hardware, compiler and microarchitecture for numerical computing
18. Application-aware hardware adaptation for SoCs
19. Energy efficiency in real-time many-core systems: hierarchical, stochastic-aware
20. Out-of-order processors for reliable, energy-efficient real-time systems

Interconnect and coherence themes dominate the top ten (ranks 1, 3, 4, 6, 11 share atoms).
