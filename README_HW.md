# Alien Space of Science on computer-hardware papers

This replicates *The Alien Space of Science* (arXiv 2603.01092) on a hardware corpus
instead of LLM papers. The method code is in `alien-space-of-science-main/`, the
upstream repository with its December 2026 temporal-validation update merged in.
This folder adds a corpus, metadata-only atomization, and a one-command runner.

## Quick start (Windows PowerShell, from `E:\dataset`)

1. Get a free Gemini key at https://aistudio.google.com/apikey. Copy `.env.example`
   to `.env` and fill in `GEMINI_API_KEY=...`.
2. Check the whole chain offline in a few minutes. This step needs no key:

   ```powershell
   python run_hw_pipeline.py --smoke
   ```
3. Run a 200-paper pilot to check the prompts and your quota:

   ```powershell
   python run_hw_pipeline.py --max-papers 200 --allow-partial --workspace hw_runs/pilot
   ```
4. Run the full pipeline. You can rerun the same command at any time; finished
   stages are skipped and atomization resumes paper by paper:

   ```powershell
   python run_hw_pipeline.py
   ```

`python run_hw_pipeline.py --status` shows progress. `--only <stage>`, `--from`,
`--until` and `--force` let you rerun parts.

## What each stage does, and how it maps to the paper

| Stage | Paper | Notes for this corpus |
|---|---|---|
| `prep` | A.1 corpus | `prepare_corpus.py`: cleans abstracts, drops front matter, very short abstracts and duplicates. Output: 16,399 papers (2000–2027) from 67 DBLP architecture/EDA/FPGA/test venues, 35,263 DBLP-disambiguated authors. |
| `atomize` | A.3–A.4 conceptual units | Works from **title + abstract + keywords** (most PDFs are paywalled), with your two-stage extract → rate prompts (`atomization/metadata_prompts.py`). Non-weak ideas become conceptual units. Uses about 2 LLM calls per paper on the free Gemini pool. |
| `cluster` | 3.1 / A.5 / B | BGE-large embeddings, UMAP (10-D, 30 neighbours), HDBSCAN (eom). The paper used `min_cluster_size = min_samples = 15` on 82k units; smaller corpora are scaled down automatically. Atoms are named by Gemini with a hardware prompt. |
| `reassign` | B, 80% coverage | Noise units are assigned to their nearest centroid until 80% of units are covered. |
| `datasets` | A.6 | Coherence records use 10 permutations per paper with ≥2 atoms. Availability records use author repertoires with subset/complement queries. |
| `train-coherence` | 3.2 / A.7.1 | Causal transformer over atom tokens. |
| `train-availability` | 3.3 / A.7.3 | Dual encoder trained with symmetric InfoNCE, plus the author bank. |
| `sample` | 3.4 | Ranks atom triples by F_β = (1−β)·z(C) + β·z(U), for β ∈ {0, 0.4, 0.7, 1}, keeping the top 300. |
| `evaluate` | 5.1, 5.3, Table 1 | Controlled pools (paper-match > random > disjoint; author-supported > random > zero-support). Diversity: atoms, effective atoms, Vendi, repeated pairs, near-duplicates. Scores of the Alien, coherence-only, unavailability-only and uniform-random portfolios. |
| `temporal` | 5.2 / C.2 | Builds a frozen vocabulary and both models from papers ≤ `--cutoff-year` (default 2024). Later atoms are projected onto that vocabulary, and the stage reports recovery and enrichment over chance for all, recurring, new and strictly novel later triples. |
| `reconstruct` | 3.4 decoding | Turns the top β = 0.7 triples into research sketches with Gemini. |

All outputs go to `hw_runs/main/`. The headline tables are written to
`results/eval/evaluation.md` and `results/temporal/results.json`.

## Training profiles

* `paper` is selected automatically when CUDA is available. It uses the exact
  settings from Tables 5–6 and exhaustive scoring of every triple.
* `cpu` is the default on this machine, because torch is a CPU build and there is
  no GPU. It uses smaller models, fewer epochs and fewer availability records per
  author, and it samples candidates from the coherence model. Expect a few hours
  in total. If you install a CUDA build of torch, the pipeline switches to `paper`
  automatically.

## Differences from the paper you should report

* **Abstracts, not full text.** The paper compresses each full PDF into a two-page
  summary before extracting units (~5 per paper). Abstracts give fewer units per
  paper, so expect fewer atoms per paper after reassignment (the paper had 3.38).
  The coherence model learns only from papers with ≥2 atoms.
* **Community coverage.** Availability is relative to the authors in the corpus.
  By default the corpus is the 16k papers that have a PDF link (an open-access
  subset). `--full-corpus` adds the ~87k papers that have an abstract but no PDF
  link (`hw_corpus/prepared_full/`, 103,700 papers, 118k authors). That is much
  closer to the paper's "near-complete coverage" assumption, but it costs about
  6× more LLM calls.
* **Free-tier decoder and judges.** Decoding uses the Gemini free pool, not
  Claude Opus 4.7. The human, LLM-tournament and autoresearch evaluations are not
  automated here. To compare against LLM baselines, put their combinations as JSON
  lists of atom IDs into `hw_runs/main/baselines/` and rerun
  `--only evaluate --force`.
* **Temporal split.** The paper predicted one year ahead (≤2024 → 2025). Here the
  later set is everything after the cutoff (2025–2027 by default).

## Files

* `run_hw_pipeline.py` – the runner (see `--help`)
* `prepare_corpus.py` – corpus cleaning (`--include-no-pdf` builds the full variant)
* `build_hw_corpus.py` – original DBLP/OpenAlex/arXiv corpus builder (already run)
* `alien-space-of-science-main/atomization/llm_client.py` – free-tier Gemini model
  pool: pacing, cool-downs, fallback, `.env` loading. `ALIEN_MODEL_POOL` overrides
  the model list.
* `alien-space-of-science-main/generation/evaluate.py` – offline evaluation (new)
