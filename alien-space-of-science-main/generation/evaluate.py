"""Offline evaluation of the learned scores and sampled portfolios (no LLM calls).

Reproduces the parts of the paper's evaluation that need no human or LLM judge:

* Controlled-pool diagnostics (Section 5.1 / Appendix C.1): coherence should rank
  exact paper atom sets > random sets > pairwise-disjoint sets; availability
  should rank sets inside some author's repertoire > random > sets no author covers.
* Portfolio diversity (Section 5.3 / Table 1): distinct atoms, effective atoms
  exp(H), Vendi score over Jaccard similarity, repeated pairs, near-duplicates.
* Score space (Figure 4, right): mean coherence and availability per portfolio.

Portfolios: the Alien selection (a ``sample`` results.json), uniform random sets,
and any extra ``--portfolio name=path`` (a results.json, a combinations.json with
``cluster_ids`` entries, or a JSON list of atom-id lists, e.g. LLM baselines).
"""
import argparse
import json
import math
import random
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
import torch

from generation.sample import score_sets_coherence
from generation.scoring import load_author_embeddings, load_availability_model, load_model, score_sets_alien


# ---------------------------------------------------------------------------
# portfolio loading and diversity
# ---------------------------------------------------------------------------
def load_portfolio(path: Path, limit: int | None = None) -> list[tuple[int, ...]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "top_k_sequences" in data:
        sets = [s["cluster_ids"] for s in data["top_k_sequences"]]
    elif isinstance(data, dict) and "combinations" in data:
        sets = [c["cluster_ids"] for c in data["combinations"]]
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        sets = [c["cluster_ids"] for c in data]
    else:
        sets = data
    sets = [tuple(sorted(int(a) for a in s)) for s in sets]
    return sets[:limit] if limit else sets


def vendi_score(sets: list[tuple[int, ...]]) -> float:
    """exp(entropy of the eigenvalues of K/n), K = pairwise Jaccard similarity."""
    n = len(sets)
    if n == 0:
        return 0.0
    as_sets = [set(s) for s in sets]
    k = np.empty((n, n))
    for i in range(n):
        for j in range(i, n):
            inter = len(as_sets[i] & as_sets[j])
            sim = inter / len(as_sets[i] | as_sets[j])
            k[i, j] = k[j, i] = sim
    eig = np.linalg.eigvalsh(k / n)
    eig = eig[eig > 1e-12]
    return float(np.exp(-np.sum(eig * np.log(eig))))


def diversity(sets: list[tuple[int, ...]]) -> dict:
    atom_counts = Counter(a for s in sets for a in s)
    total = sum(atom_counts.values())
    p = np.array(list(atom_counts.values()), dtype=float) / max(total, 1)
    pair_counts = Counter(pair for s in sets for pair in combinations(s, 2))
    k = len(sets[0]) if sets else 0
    near = 0
    for i, s in enumerate(sets):
        si = set(s)
        if any(len(si & set(t)) >= max(k - 1, 1) for j, t in enumerate(sets) if j != i):
            near += 1
    return dict(
        ideas=len(sets),
        distinct_sets=len(set(sets)),
        atoms=len(atom_counts),
        effective_atoms=float(np.exp(-np.sum(p * np.log(p)))) if total else 0.0,
        vendi=vendi_score(sets),
        repeated_pairs=int(sum(c - 1 for c in pair_counts.values())),
        total_pairs=int(sum(pair_counts.values())),
        near_duplicate_share=near / len(sets) if sets else 0.0,
    )


# ---------------------------------------------------------------------------
# controlled pools
# ---------------------------------------------------------------------------
def paper_atom_sets(clusters: dict) -> list[frozenset]:
    by_paper = defaultdict(set)
    for row in clusters["atom_assignments"]:
        if row["cluster"] != -1:
            by_paper[row["paper_id"]].add(int(row["cluster"]))
    return [frozenset(s) for s in by_paper.values() if s]


def controlled_pools(atom_ids, papers, profiles, k, n, rng):
    """Paper-match, random, disjoint, author-supported and zero-support k-sets."""
    exact = sorted({tuple(sorted(s)) for s in papers if len(s) == k})
    together = defaultdict(set)
    for s in papers:
        for a in s:
            together[a].update(s)
    repertoires = [frozenset(p) for p in profiles if len(p) >= k]
    by_atom = defaultdict(list)
    for idx, rep in enumerate(repertoires):
        for a in rep:
            by_atom[a].append(idx)

    def support(s):
        # Number of authors whose repertoire contains every atom of s.
        candidates = set(by_atom.get(s[0], ()))
        for a in s[1:]:
            candidates &= set(by_atom.get(a, ()))
            if not candidates:
                return 0
        return len(candidates)

    pools = {"paper_match": rng.sample(exact, min(n, len(exact)))}
    pools["random"] = [tuple(sorted(rng.sample(atom_ids, k))) for _ in range(n)]
    disjoint, tries = [], 0
    while len(disjoint) < n and tries < n * 200:
        tries += 1
        s = tuple(sorted(rng.sample(atom_ids, k)))
        if all(b not in together[a] for a, b in combinations(s, 2)):
            disjoint.append(s)
    pools["disjoint"] = disjoint
    if repertoires:
        supported, zero, tries = [], [], 0
        while (len(supported) < n or len(zero) < n) and tries < n * 200:
            tries += 1
            if len(supported) < n:
                rep = sorted(rng.choice(repertoires))
                s = tuple(sorted(rng.sample(rep, k)))
                if support(s) >= 3:
                    supported.append(s)
            if len(zero) < n:
                s = tuple(sorted(rng.sample(atom_ids, k)))
                if support(s) == 0:
                    zero.append(s)
        pools["author_supported"] = supported
        pools["zero_support"] = zero
    return {name: sets for name, sets in pools.items() if sets}


# ---------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--clusters", type=Path, required=True, help="The clusters file the models were trained on")
    p.add_argument("--coherence-model", type=Path, required=True)
    p.add_argument("--availability-model", type=Path, required=True)
    p.add_argument("--profiles", type=Path, help="availability dataset profiles.json (author repertoires)")
    p.add_argument("--alien", type=Path, help="sample results.json of the Alien sampler (beta 0.7)")
    p.add_argument("--portfolio", action="append", default=[], metavar="NAME=PATH",
                   help="Extra portfolio to compare (repeatable)")
    p.add_argument("--n", type=int, default=300, help="Ideas per portfolio (paper: 300)")
    p.add_argument("--k", type=int, default=3)
    p.add_argument("--pool-size", type=int, default=2000, help="Sets per controlled pool")
    p.add_argument("--output-dir", type=Path, default=Path("results/eval"))
    p.add_argument("--batch-size", type=int, default=512)
    p.add_argument("--tt-top-k", type=int, default=10)
    p.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    device = args.device if args.device != "auto" else ("cuda" if torch.cuda.is_available() else "cpu")
    rng = random.Random(args.seed)

    clusters = json.loads(args.clusters.read_text(encoding="utf-8"))
    coherence_model, coherence_tm = load_model(str(args.coherence_model))
    coherence_model.to(device).eval()
    availability_model, availability_tm = load_availability_model(str(args.availability_model))
    availability_model.to(device).eval()
    authors, _ = load_author_embeddings(str(args.availability_model), device="cpu")
    authors = authors.to(device)
    atom_ids = sorted(int(c) for c in coherence_tm.raw["cluster_to_token_id"])

    def score(sets):
        sets = list(sets)
        coh = score_sets_coherence(sets, coherence_model, coherence_tm, device=device, batch_size=args.batch_size)
        unav = score_sets_alien(sets, availability_model, availability_tm, author_embeddings=authors,
                                device=device, batch_size=args.batch_size, top_k_authors=args.tt_top_k)
        return np.asarray(coh), -np.asarray(unav)

    def describe(values):
        return dict(mean=float(np.mean(values)), std=float(np.std(values)), n=int(len(values)))

    report = {"atoms": len(atom_ids), "k": args.k}

    # 1) controlled pools
    profiles = []
    if args.profiles and args.profiles.is_file():
        raw = json.loads(args.profiles.read_text(encoding="utf-8"))
        profiles = [v["atoms"] for v in raw.values()]
    pools = controlled_pools(atom_ids, paper_atom_sets(clusters), profiles, args.k, args.pool_size, rng)
    report["controlled_pools"] = {}
    for name, sets in pools.items():
        coh, avail = score(sets)
        report["controlled_pools"][name] = dict(coherence=describe(coh), availability=describe(avail))

    # 2) portfolios
    portfolios = {}
    if args.alien and args.alien.is_file():
        portfolios["alien"] = load_portfolio(args.alien, args.n)
    for item in args.portfolio:
        name, _, path = item.partition("=")
        if Path(path).is_file():
            portfolios[name] = load_portfolio(Path(path), args.n)
        else:
            print(f"  skipping portfolio {name}: {path} not found", file=sys.stderr)
    portfolios["uniform_random"] = [tuple(sorted(rng.sample(atom_ids, args.k))) for _ in range(args.n)]
    report["portfolios"] = {}
    for name, sets in portfolios.items():
        coh, avail = score(sets)
        report["portfolios"][name] = dict(**diversity(sets), coherence=describe(coh), availability=describe(avail))

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = args.output_dir / "evaluation.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    lines = [f"# Evaluation ({len(atom_ids)} atoms, k={args.k})", "",
             "## Controlled pools (coherence: higher = more paper-like; availability: higher = more available)", "",
             "| pool | n | coherence | availability |", "|---|---:|---:|---:|"]
    for name, r in report["controlled_pools"].items():
        c, a = r["coherence"], r["availability"]
        lines.append(f"| {name} | {c['n']} | {c['mean']:.3f} ± {c['std']:.3f} | {a['mean']:.3f} ± {a['std']:.3f} |")
    lines += ["", "## Portfolio diversity and scores", "",
              "| portfolio | atoms | eff. atoms | Vendi | rep. pairs | near-dup | coherence | availability |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, r in report["portfolios"].items():
        lines.append(f"| {name} | {r['atoms']} | {r['effective_atoms']:.1f} | {r['vendi']:.1f} | "
                     f"{r['repeated_pairs']} | {100 * r['near_duplicate_share']:.1f}% | "
                     f"{r['coherence']['mean']:.3f} | {r['availability']['mean']:.3f} |")
    table = "\n".join(lines) + "\n"
    (args.output_dir / "evaluation.md").write_text(table, encoding="utf-8")
    print(table)
    print(f"Saved {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
