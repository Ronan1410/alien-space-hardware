#!/usr/bin/env python3
"""Alien Space of Science on computer-hardware papers: the whole pipeline, one command.

    python run_hw_pipeline.py                 # run (or resume) everything
    python run_hw_pipeline.py --smoke         # offline end-to-end check, no API key needed
    python run_hw_pipeline.py --status        # show what is done
    python run_hw_pipeline.py --only cluster  # run one stage (repeatable)
    python run_hw_pipeline.py --from train-coherence --force

Stages (each is skipped when its output exists, so rerunning resumes):

  prep               clean the corpus            -> hw_corpus/prepared/
  atomize            abstract -> rated ideas     -> <ws>/papers/<id>/refined_ideas.json   (Gemini)
  cluster            embed + UMAP + HDBSCAN      -> <ws>/atoms/clusters.json              (Gemini names)
  reassign           noise -> 80% coverage       -> <ws>/atoms/reassigned/clusters_0.80.json
  datasets           coherence + availability    -> <ws>/data/
  train-coherence    causal transformer          -> <ws>/models/coherence/
  train-availability dual encoder + author bank  -> <ws>/models/availability/
  sample             rank atom triples by F_beta -> <ws>/results/sample/k3/beta_*/results.json
  evaluate           score checks + diversity    -> <ws>/results/eval/evaluation.md
  temporal           frozen pre-cutoff models    -> <ws>/results/temporal/results.json
  reconstruct        decode top ideas to prose   -> <ws>/reconstructions/                 (Gemini)

Only atomize, cluster naming and reconstruct call an LLM (the free-tier Gemini pool in
alien-space-of-science-main/atomization/llm_client.py). Put GEMINI_API_KEY in E:\\dataset\\.env
or the environment. If the daily free quota runs out, atomize stops cleanly; rerun the same
command the next day and it continues where it stopped.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT / "alien-space-of-science-main"
CORPUS = ROOT / "hw_corpus"
STAGES = ["prep", "atomize", "cluster", "reassign", "datasets", "train-coherence",
          "train-availability", "sample", "evaluate", "temporal", "reconstruct"]
LLM_STAGES = {"atomize", "reconstruct"}

# Training settings. "paper" reproduces Tables 5-6 of the paper (needs a CUDA GPU);
# "cpu" is a scaled-down configuration that finishes in hours on a laptop CPU.
PROFILES = {
    "paper": dict(
        coherence=["--epochs", "30", "--batch-size", "64", "--gradient-accumulation-steps", "2",
                   "--learning-rate", "0.0001", "--warmup-steps", "1000", "--max-seq-len", "32",
                   "--d-model", "768", "--num-layers", "6", "--nhead", "12"],
        availability_data=["--pool-cap", "30", "--per-author-budget", "20000"],
        availability=["--batch-size", "4096", "--epochs", "100"],
        sample=["--exhaustive-ks", "3"],
    ),
    "cpu": dict(
        coherence=["--epochs", "12", "--batch-size", "64", "--gradient-accumulation-steps", "2",
                   "--learning-rate", "0.0003", "--warmup-steps", "500", "--max-seq-len", "32",
                   "--d-model", "384", "--num-layers", "4", "--nhead", "6"],
        availability_data=["--pool-cap", "12", "--per-author-budget", "600"],
        availability=["--batch-size", "1024", "--epochs", "6", "--warmup", "300",
                      "--d-model", "256", "--layers", "3", "--heads", "4", "--ffn", "1024"],
        sample=["--n-gen", "30000"],
    ),
    "smoke": dict(
        coherence=["--epochs", "1", "--batch-size", "64", "--gradient-accumulation-steps", "1",
                   "--learning-rate", "0.001", "--warmup-steps", "10", "--max-seq-len", "32",
                   "--d-model", "64", "--num-layers", "2", "--nhead", "2"],
        availability_data=["--pool-cap", "8", "--per-author-budget", "40"],
        availability=["--batch-size", "256", "--epochs", "1", "--warmup", "10",
                      "--d-model", "64", "--layers", "1", "--heads", "2", "--ffn", "128"],
        sample=["--n-gen", "2000"],
    ),
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def say(msg: str) -> None:
    print(f"\n[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def env_for_children(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", TOKENIZERS_PARALLELISM="false")
    env.setdefault("WANDB_MODE", "disabled")
    env.update(extra or {})
    return env


def run(cmd: list, *, cwd: Path = REPO, env_extra: dict | None = None, allow_codes=(0,)) -> int:
    cmd = [str(c) for c in cmd]
    shown = " ".join(f'"{c}"' if " " in c else c for c in cmd)
    print(f"  $ {shown}", flush=True)
    code = subprocess.call(cmd, cwd=cwd, env=env_for_children(env_extra))
    if code not in allow_codes:
        raise SystemExit(f"\nStage command failed with exit code {code}. Fix the error above and rerun; "
                         "finished stages are skipped automatically.")
    return code


def alien(*args, **kw) -> int:
    return run([sys.executable, "alien.py", *args], **kw)


def load_dotenv() -> None:
    for path in (ROOT / ".env", REPO / ".env"):
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip().removeprefix("export ").strip(), v.strip().strip("'\""))


_LOCK_HANDLE = None


def acquire_lock(ws: Path) -> None:
    """Allow one runner per workspace; the OS releases the lock when the process exits."""
    global _LOCK_HANDLE
    _LOCK_HANDLE = open(ws / ".run.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            _LOCK_HANDLE.seek(0)
            msvcrt.locking(_LOCK_HANDLE.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_LOCK_HANDLE, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit(f"Another run is already working in {ws}; not starting a second copy.")


def count_jsonl(path: Path) -> int:
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def has_cuda() -> bool:
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False


class Paths:
    def __init__(self, ws: Path, args):
        self.ws = ws
        self.papers = ws / "papers"
        self.atoms = ws / "atoms"
        self.clusters = self.atoms / "clusters.json"
        self.embeddings = self.atoms / "clusters.npy"
        self.reassigned = self.atoms / "reassigned"
        self.clusters80 = self.reassigned / "clusters_0.80.json"
        self.coh_data = ws / "data" / "coherence"
        self.av_data = ws / "data" / "availability"
        self.coh_model = ws / "models" / "coherence"
        self.av_model = ws / "models" / "availability"
        self.sample = ws / "results" / "sample"
        self.eval = ws / "results" / "eval"
        self.temporal = ws / "temporal"
        self.temporal_results = ws / "results" / "temporal"
        self.reconstructions = ws / "reconstructions"
        prepared = CORPUS / ("prepared_full" if args.full_corpus else "prepared")
        self.input = Path(args.input) if args.input else (
            prepared / "papers_metadata.jsonl" if (prepared / "papers_metadata.jsonl").exists()
            else CORPUS / "metadata_atomization" / "papers_metadata.jsonl")
        self.db = Path(args.db) if args.db else (
            prepared / "hw-papers.db" if (prepared / "hw-papers.db").exists() else CORPUS / "hw-papers.db")
        self.prepared = prepared
        self.input, self.db = self.input.resolve(), self.db.resolve()


def done(stage: str, P: Paths) -> bool:
    return {
        "prep": P.prepared.joinpath("papers_metadata.jsonl").exists() and P.prepared.joinpath("hw-papers.db").exists(),
        "atomize": (P.ws / "ATOMIZED").exists(),
        "cluster": P.clusters.exists() and P.embeddings.exists(),
        "reassign": P.clusters80.exists(),
        "datasets": (P.coh_data / "coherence_train.jsonl").exists() and (P.av_data / "READY").exists(),
        "train-coherence": (P.coh_model / "model.pt").exists(),
        "train-availability": (P.av_model / "author_embeddings.pt").exists(),
        "sample": (P.sample / "beta_sweep_summary.json").exists(),
        "evaluate": (P.eval / "evaluation.json").exists(),
        "temporal": (P.temporal_results / "results.json").exists(),
        "reconstruct": (P.reconstructions / "DONE").exists(),
    }[stage]


def cluster_params(n_units: int, override: int | None, method: str = "eom") -> list[str]:
    # Paper (Appendix B): UMAP 10-D, 30 neighbours, HDBSCAN min_cluster_size = min_samples = 15
    # on 82k units. Smaller corpora get proportionally smaller clusters (floor 4) and fewer
    # UMAP neighbours: 30 neighbours on a few thousand units merges everything into 1-2 blobs.
    size = override or max(4, min(15, round(n_units / 5500)))
    neighbours = 30 if n_units >= 20000 else 15
    return ["--min-cluster-size", str(size), "--min-samples", str(size), "--umap-neighbors", str(neighbours),
            "--umap-components", "10", "--umap-min-dist", "0.0", "--cluster-selection-method", method]


MIN_ATOMS = 20


def run_cluster(base_cmd: list, output: Path, n_units: int, args) -> None:
    """Cluster; if HDBSCAN collapses into too few atoms, redo it with leaf selection."""
    alien(*base_cmd, *cluster_params(n_units, args.min_cluster_size), env_extra=args.child_env)
    n = len(json.loads(output.read_text(encoding="utf-8")).get("clusters", {}))
    if n < MIN_ATOMS:
        say(f"Only {n} atoms came out; re-clustering with leaf selection (finer clusters).")
        output.unlink()  # cached results are reused when parameters look unchanged
        alien(*base_cmd, *cluster_params(n_units, args.min_cluster_size, "leaf"), env_extra=args.child_env)
        n = len(json.loads(output.read_text(encoding="utf-8")).get("clusters", {}))
        if n < MIN_ATOMS:
            say(f"WARNING: still only {n} atoms. The corpus may be too small; try --min-cluster-size 3.")


def count_units(papers_dir: Path) -> int:
    n = 0
    for f in papers_dir.glob("*/refined_ideas.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        n += sum(1 for r in data.get("ratings", []) if r.get("quality") != "weak"
                 and (r.get("revised_idea") or r.get("idea")))
    return n


# ---------------------------------------------------------------------------
# stages
# ---------------------------------------------------------------------------
def stage_prep(P: Paths, args):
    script = ROOT / "prepare_corpus.py"
    if not script.exists():
        say(f"prepare_corpus.py not found; using the unprocessed export {P.input}")
        return
    cmd = [sys.executable, script, "--workdir", CORPUS, "--out-dir", P.prepared]
    if args.full_corpus:
        cmd.append("--include-no-pdf")
    run(cmd, cwd=ROOT)
    P.input, P.db = P.prepared / "papers_metadata.jsonl", P.prepared / "hw-papers.db"


def stage_atomize(P: Paths, args):
    if args.smoke:
        return smoke_atomize(P, args)
    source = P.input
    if args.max_papers:
        # Pilot: a seeded random sample across all years (the corpus file is sorted by year).
        source = P.ws / "pilot_input.jsonl"
        if not source.exists():
            rows = [line for line in open(P.input, encoding="utf-8")
                    if line.strip() and json.loads(line).get("abstract", "").strip()]
            rows = random.Random(42).sample(rows, min(args.max_papers, len(rows)))
            source.write_text("".join(rows), encoding="utf-8")
    cmd = ["atomize-metadata", source, "--output-dir", P.papers, "--concurrency", str(args.concurrency)]
    alien(*cmd)
    expected = sum(1 for line in open(source, encoding="utf-8")
                   if line.strip() and json.loads(line).get("abstract", "").strip())
    finished = sum(1 for _ in P.papers.glob("*/refined_ideas.json"))
    summary = json.loads((P.papers / "summary.json").read_text(encoding="utf-8")) if (P.papers / "summary.json").exists() else {}
    say(f"Atomized {finished:,} of {expected:,} papers.")
    if finished < expected and not args.allow_partial:
        hint = ("The free daily quota is spent; rerun the same command tomorrow to continue."
                if summary.get("quota_exhausted") else
                "Some papers failed; rerun the same command to retry them.")
        raise SystemExit(f"{hint}\n(Or pass --allow-partial to continue with the {finished:,} papers done so far.)")
    (P.ws / "ATOMIZED").write_text(f"{finished}\n", encoding="utf-8")


def smoke_atomize(P: Paths, args):
    """Fake atomization for the offline check: abstract sentences stand in for ideas."""
    rng = random.Random(0)
    records = [json.loads(line) for line in open(P.input, encoding="utf-8") if line.strip()]
    records = [r for r in records if len(r.get("abstract", "")) > 200]
    rng.shuffle(records)
    records = records[: args.max_papers or 2500]
    for r in records:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", r["abstract"]) if 60 <= len(s.strip()) <= 400]
        ratings = [dict(idea=s, quality="strong", revised_idea=None, rationale="smoke") for s in sentences[:5]]
        d = P.papers / r["paper_id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "refined_ideas.json").write_text(json.dumps(dict(ratings=ratings, _metadata=dict(
            paper_id=r["paper_id"], title=r["title"], venue_year=r["venue_year"]))), encoding="utf-8")
    (P.ws / "ATOMIZED").write_text(f"{len(records)}\n", encoding="utf-8")
    say(f"[smoke] wrote fake atoms for {len(records):,} papers")


def stage_cluster(P: Paths, args):
    P.atoms.mkdir(parents=True, exist_ok=True)
    n_units = count_units(P.papers)
    if n_units == 0:
        raise SystemExit("No non-weak ideas found under the papers directory; run atomize first.")
    say(f"Clustering {n_units:,} conceptual units")
    cmd = ["cluster", "--papers-dir", P.papers, "--output", P.clusters, "--embeddings-path", P.embeddings]
    if args.smoke or not os.environ.get("GEMINI_API_KEY"):
        if not args.smoke:
            say("GEMINI_API_KEY not set: atoms are named after their most central member. "
                "Rerun `--only cluster --force` with a key to get LLM names (embeddings are cached).")
        cmd.append("--skip-naming")
    run_cluster(cmd, P.clusters, n_units, args)


def stage_reassign(P: Paths, args):
    alien("reassign-noise", "--clusters", P.clusters, "--embeddings-path", P.embeddings,
          "--checkpoints", "0.80", "--output-dir", P.reassigned)


def make_datasets(P: Paths, args, clusters: Path, coh_out: Path, av_out: Path):
    for d in (coh_out, av_out):
        if d.exists():
            shutil.rmtree(d)
    alien("make-datasets", "--clusters", clusters, "--vocab", REPO / "data" / "vocab.json",
          "--split", "0.9", "--output-dir", coh_out)
    alien("make-availability", "--clusters", clusters, "--db", P.db,
          "--token-mapping", coh_out / "token_mapping.json", "--output-dir", av_out,
          *PROFILES[args.profile]["availability_data"])


def stage_datasets(P: Paths, args):
    make_datasets(P, args, P.clusters80, P.coh_data, P.av_data)


def train_coherence(args, data: Path, out: Path):
    alien("train-coherence", "--train", data / "coherence_train.jsonl", "--val", data / "coherence_val.jsonl",
          "--token-mapping", data / "token_mapping.json", "--output-dir", out,
          *PROFILES[args.profile]["coherence"])


def train_availability(args, data: Path, out: Path):
    opts = list(PROFILES[args.profile]["availability"])
    meta = json.loads((data / "metadata.json").read_text(encoding="utf-8"))
    counts = meta.get("counts", {})
    usable = min(counts.get("train_usable", 0), counts.get("val_usable", 0) * 9) or counts.get("train_usable", 0)
    i = opts.index("--batch-size")
    batch = int(opts[i + 1])
    if args.batch_size:
        opts[i + 1] = str(args.batch_size)
    elif usable and batch > usable // 10:
        # Small corpora: the trainer needs full batches and a non-empty validation split.
        opts[i + 1] = str(max(16, usable // 10))
        say(f"Only {usable:,} availability records; batch size {batch} -> {opts[i + 1]}")
    alien("train-availability", "--dataset", data, "--output-dir", out, *opts)


def stage_train_coherence(P: Paths, args):
    train_coherence(args, P.coh_data, P.coh_model)


def stage_train_availability(P: Paths, args):
    train_availability(args, P.av_data, P.av_model)


def stage_sample(P: Paths, args):
    alien("sample", "--coherence-model", P.coh_model, "--availability-model", P.av_model,
          "--token-mapping", P.coh_data / "token_mapping.json", "--ks", "3",
          "--betas", "0.0", "0.4", "0.7", "1.0", "--top-k", "300", "--output-dir", P.sample,
          *PROFILES[args.profile]["sample"])


def stage_evaluate(P: Paths, args):
    k3 = P.sample / "k3"
    cmd = ["evaluate", "--clusters", P.clusters80, "--coherence-model", P.coh_model,
           "--availability-model", P.av_model, "--profiles", P.av_data / "profiles.json",
           "--alien", k3 / "beta_0.7" / "results.json", "--output-dir", P.eval]
    for beta, name in (("0", "coherence_only"), ("1", "unavailability_only")):
        cmd += ["--portfolio", f"{name}={k3 / f'beta_{beta}' / 'results.json'}"]
    for extra in sorted((P.ws / "baselines").glob("*.json")) if (P.ws / "baselines").exists() else []:
        cmd += ["--portfolio", f"{extra.stem}={extra}"]
    if args.smoke:
        cmd += ["--pool-size", "300"]
    alien(*cmd)


def stage_temporal(P: Paths, args):
    """Paper Section 5.2: vocabulary and both models from papers <= cutoff only."""
    T = P.temporal
    T.mkdir(parents=True, exist_ok=True)
    cut = str(args.cutoff_year)
    pre_clusters, pre_emb = T / "clusters.json", T / "clusters.npy"
    frozen80, projected = T / "clusters_0.80.json", T / "clusters_frozen.json"
    if not pre_clusters.exists():
        n_units = count_units(P.papers)
        run_cluster(["cluster", "--papers-dir", P.papers, "--max-venue-year", cut, "--db", P.db, "--skip-naming",
                     "--output", pre_clusters, "--embeddings-path", pre_emb], pre_clusters, int(n_units * 0.8), args)
    if not frozen80.exists():
        alien("reassign-noise", "--clusters", pre_clusters, "--embeddings-path", pre_emb,
              "--checkpoints", "0.80", "--output-dir", T)
    if not projected.exists():
        alien("project", "--clusters", frozen80, "--embeddings", pre_emb, "--units", P.clusters,
              "--db", P.db, "--max-venue-year", cut, "--output", projected, env_extra=args.child_env)
    coh, av = T / "coherence", T / "availability"
    if not (av / "READY").exists():
        make_datasets(P, args, frozen80, coh, av)
    cm, am = P.ws / "models" / "temporal_coherence", P.ws / "models" / "temporal_availability"
    if not (cm / "model.pt").exists():
        train_coherence(args, coh, cm)
    if not (am / "author_embeddings.pt").exists():
        train_availability(args, av, am)
    alien("temporal", "--clusters", projected, "--coherence-model", cm, "--availability-model", am,
          "--max-venue-year", cut, "--top-k", "1000", "10000", "--output-dir", P.temporal_results)


def stage_reconstruct(P: Paths, args):
    if args.smoke:
        say("[smoke] reconstruct skipped (needs the LLM)")
        return
    alien("reconstruct", "--method", "inference", "--clusters", P.clusters80,
          "--results", P.sample / "k3" / "beta_0.7" / "results.json", "--top-k", str(args.reconstruct_top_k),
          "--output-dir", P.reconstructions, "--max-concurrent", "4")
    (P.reconstructions / "DONE").write_text("ok\n", encoding="utf-8")


RUNNERS = {
    "prep": stage_prep, "atomize": stage_atomize, "cluster": stage_cluster, "reassign": stage_reassign,
    "datasets": stage_datasets, "train-coherence": stage_train_coherence,
    "train-availability": stage_train_availability, "sample": stage_sample, "evaluate": stage_evaluate,
    "temporal": stage_temporal, "reconstruct": stage_reconstruct,
}


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", help="Output folder (default hw_runs/main, or hw_runs/smoke with --smoke)")
    ap.add_argument("--input", help="Metadata JSONL (default: hw_corpus/prepared/papers_metadata.jsonl)")
    ap.add_argument("--db", help="SQLite paper/author DB (default: hw_corpus/prepared/hw-papers.db)")
    ap.add_argument("--full-corpus", action="store_true",
                    help="Also atomize the ~87k papers that have an abstract but no PDF link "
                         "(better author coverage; ~6x more LLM calls)")
    ap.add_argument("--profile", choices=sorted(PROFILES), help="Training size (default: paper on CUDA, else cpu)")
    ap.add_argument("--only", action="append", choices=STAGES, help="Run just this stage (repeatable)")
    ap.add_argument("--from", dest="start", choices=STAGES, help="Start at this stage")
    ap.add_argument("--until", choices=STAGES, help="Stop after this stage")
    ap.add_argument("--skip", action="append", choices=STAGES, default=[], help="Skip a stage (repeatable)")
    ap.add_argument("--force", action="store_true", help="Rerun the selected stages even if their output exists")
    ap.add_argument("--status", action="store_true", help="Show which stages are done and exit")
    ap.add_argument("--smoke", action="store_true", help="Offline end-to-end test on fake atoms (minutes, no API key)")
    ap.add_argument("--max-papers", type=int, help="Atomize only the first N papers (pilot runs)")
    ap.add_argument("--allow-partial", action="store_true", help="Continue past an unfinished atomization")
    ap.add_argument("--concurrency", type=int, default=8, help="Papers in flight during atomization")
    ap.add_argument("--min-cluster-size", type=int, help="Override HDBSCAN min_cluster_size/min_samples")
    ap.add_argument("--cutoff-year", type=int, default=2024, help="Temporal test: train on papers up to this year")
    ap.add_argument("--batch-size", type=int, help="Override the availability-model training batch size")
    ap.add_argument("--reconstruct-top-k", type=int, default=20, help="Ideas to decode into proposals")
    args = ap.parse_args()

    load_dotenv()
    if args.smoke:
        args.profile = args.profile or "smoke"
        args.child_env = {"ALIEN_EMBEDDING_MODEL": "hashing"}
    else:
        args.profile = args.profile or ("paper" if has_cuda() else "cpu")
        args.child_env = {}
    ws = Path(args.workspace) if args.workspace else ROOT / "hw_runs" / ("smoke" if args.smoke else "main")
    ws = ws.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    P = Paths(ws, args)

    if args.status:
        print(f"workspace: {ws}\ninput: {P.input}\ndb: {P.db}")
        for s in STAGES:
            print(f"  [{'x' if done(s, P) else ' '}] {s}")
        return

    acquire_lock(ws)
    stages = list(args.only) if args.only else STAGES[STAGES.index(args.start) if args.start else 0:
                                                       STAGES.index(args.until) + 1 if args.until else None]
    stages = [s for s in stages if s not in args.skip]
    if args.smoke and "reconstruct" in stages:
        stages.remove("reconstruct")

    needs_key = [s for s in stages if s in LLM_STAGES and not (args.smoke or (done(s, P) and not args.force))]
    if needs_key and not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit(
            "GEMINI_API_KEY is not set (needed for: " + ", ".join(needs_key) + ").\n"
            "Get a free key at https://aistudio.google.com/apikey, then either\n"
            "  * create E:\\dataset\\.env containing:  GEMINI_API_KEY=your-key\n"
            "  * or run:  $env:GEMINI_API_KEY = \"your-key\"   (PowerShell, this window only)\n"
            "To check the rest of the pipeline without a key:  python run_hw_pipeline.py --smoke")

    say(f"workspace {ws} | profile {args.profile} | input {P.input.name} | stages: {', '.join(stages)}")
    for stage in stages:
        if done(stage, P) and not args.force:
            print(f"  [skip] {stage} (already done)")
            continue
        say(f"=== {stage} ===")
        started = time.time()
        RUNNERS[stage](P, args)
        say(f"{stage} finished in {(time.time() - started) / 60:.1f} min")

    if (P.eval / "evaluation.md").exists():
        say("Evaluation summary:\n" + (P.eval / "evaluation.md").read_text(encoding="utf-8"))
    say(f"All requested stages done. Outputs are in {ws}")


if __name__ == "__main__":
    main()
