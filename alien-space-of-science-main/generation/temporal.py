"""Test whether frozen pre-cutoff scores recover atom sets published later.

Every k-atom set of the frozen vocabulary is scored with models trained only on
papers up to the cutoff year, standardized over the whole pool and ranked for
each beta. A hit is an exact match with the atom set of a later paper. Targets
are grouped as recurring (some earlier paper has exactly this set), exact-new
(none has), strictly novel (the atoms never appear together in an earlier
paper), and the least available third of all and of exact-new targets. No LLM
calls.
"""
import argparse
import json
import sys
from collections import defaultdict
import math
from itertools import combinations
from pathlib import Path

import numpy as np
import torch
from scipy.stats import hypergeom

from generation.sample import _zscore, score_sets_coherence
from generation.scoring import load_author_embeddings, load_availability_model, load_model, score_sets_alien


def paper_atom_sets(clusters, cutoff):
    """Atom sets of papers up to and after the cutoff year."""
    atoms, years = defaultdict(set), {}
    for row in clusters['atom_assignments']:
        years[row['paper_id']] = row['venue_year']
        if row['cluster'] != -1:
            atoms[row['paper_id']].add(int(row['cluster']))
    earlier = {p: frozenset(a) for p, a in atoms.items() if years[p] is None or years[p] <= cutoff}
    later = {p: frozenset(a) for p, a in atoms.items() if p not in earlier}
    return earlier, later


def find_targets(earlier, later, k):
    """Distinct k-atom sets of later papers, labelled against earlier papers."""
    exact = set(earlier.values())
    together = {frozenset(c) for s in earlier.values() for c in combinations(sorted(s), k)}
    papers = defaultdict(list)
    for paper_id, atoms in later.items():
        if len(atoms) == k:
            papers[atoms].append(paper_id)
    return [dict(atoms=sorted(s), papers=sorted(papers[s]), recurring=s in exact,
                 strictly_novel=s not in together)
            for s in sorted(papers, key=sorted)]


def score_candidates(args, candidates):
    device = args.device if args.device != 'auto' else ('cuda' if torch.cuda.is_available() else 'cpu')
    coherence_model, coherence_mapping = load_model(str(args.coherence_model))
    coherence_model.to(device).eval()
    availability_model, availability_mapping = load_availability_model(str(args.availability_model))
    availability_model.to(device).eval()
    atom_ids = {a for c in candidates for a in c}
    for mapping in (coherence_mapping, availability_mapping):
        if {int(c) for c in mapping.raw['cluster_to_token_id']} != atom_ids:
            raise ValueError('The models were not trained on this atom vocabulary')
    authors, _ = load_author_embeddings(str(args.availability_model))
    coherence = score_sets_coherence(candidates, coherence_model, coherence_mapping,
                                     device=device, batch_size=args.batch_size)
    unavailability = score_sets_alien(candidates, availability_model, availability_mapping,
                                      author_embeddings=authors.to(device), device=device,
                                      batch_size=args.batch_size, top_k_authors=args.tt_top_k)
    return coherence, unavailability


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--clusters', type=Path, default=Path('data/temporal/clusters_2024.json'))
    p.add_argument('--coherence-model', type=Path, default=Path('models/temporal_coherence_model'))
    p.add_argument('--availability-model', type=Path, default=Path('models/temporal_availability_model'))
    p.add_argument('--scores', type=Path, help='Reuse saved candidate scores instead of the models')
    p.add_argument('--max-venue-year', type=int, default=2024)
    p.add_argument('--k', type=int, default=3, help='Atoms per set')
    p.add_argument('--top-k', type=int, nargs='+', default=[1000, 10000])
    p.add_argument('--betas', type=float, nargs='+', default=[round(0.1 * i, 1) for i in range(11)])
    p.add_argument('--output-dir', type=Path, default=Path('results/temporal'))
    p.add_argument('--batch-size', type=int, default=512)
    p.add_argument('--tt-top-k', type=int, default=10)
    p.add_argument('--device', choices=['auto', 'cpu', 'cuda'], default='auto')
    p.add_argument('--sample-candidates', type=int, default=0,
                   help='When there are more candidate sets than this, score the targets plus this many '
                        'random sets and estimate the full ranking from them (exhaustive scoring of '
                        'C(atoms, k) sets does not fit in memory or time for large vocabularies)')
    p.add_argument('--seed', type=int, default=0)
    args = p.parse_args()

    clusters = json.loads(args.clusters.read_text())
    atom_ids = sorted(int(c) for c in clusters['clusters'])
    targets = find_targets(*paper_atom_sets(clusters, args.max_venue_year), args.k)
    total = math.comb(len(atom_ids), args.k)
    if args.sample_candidates and total > args.sample_candidates:
        return sampled_main(args, atom_ids, targets, total)
    candidates = list(combinations(atom_ids, args.k))
    index = {frozenset(c): i for i, c in enumerate(candidates)}

    if args.scores:
        saved = np.load(args.scores)
        coherence, unavailability = saved['coherence'], saved['unavailability']
        if len(coherence) != len(candidates):
            p.error('Saved scores do not match this vocabulary')
    else:
        coherence, unavailability = score_candidates(args, candidates)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output_dir / 'candidate_scores.npz',
                        coherence=coherence, unavailability=unavailability)

    def least_available_third(group):
        ordered = sorted(group, key=lambda i: (unavailability[i], candidates[i]))
        return np.array(np.array_split(ordered, 3)[2], dtype=int)

    rows = np.array([index[frozenset(t['atoms'])] for t in targets])
    exact_new = np.array([not t['recurring'] for t in targets])
    groups = {
        'all': rows,
        'recurring': rows[~exact_new],
        'exact_new': rows[exact_new],
        'strictly_novel': rows[[t['strictly_novel'] for t in targets]],
        'least_available': least_available_third(rows),
        'least_available_new': least_available_third(rows[exact_new]),
    }

    n = len(candidates)
    z_coherence, z_unavailability = _zscore(coherence), _zscore(unavailability)
    results = []
    for beta in args.betas:
        order = np.argsort(-((1 - beta) * z_coherence + beta * z_unavailability), kind='stable')
        for top_k in args.top_k:
            selected = np.zeros(n, dtype=bool)
            selected[order[:top_k]] = True
            for name, group in groups.items():
                hits = int(selected[group].sum())
                expected = len(group) * top_k / n
                results.append(dict(beta=beta, top_k=top_k, group=name, targets=len(group), hits=hits,
                                    enrichment=hits / expected if expected else 0.0,
                                    p_value=float(hypergeom.sf(hits - 1, n, len(group), top_k))))

    counts = {name: len(group) for name, group in groups.items()}
    summary = dict(candidates=n, max_venue_year=args.max_venue_year, k=args.k,
                   later_papers=sum(len(t['papers']) for t in targets), targets=counts)
    (args.output_dir / 'targets.json').write_text(json.dumps(targets, indent=1))
    (args.output_dir / 'results.json').write_text(json.dumps(dict(summary=summary, results=results), indent=2))

    print(f"{n:,} candidate sets; {counts['all']:,} later targets ({counts['recurring']:,} recurring, "
          f"{counts['exact_new']:,} exact-new, {counts['strictly_novel']:,} strictly novel)")
    print('Hits (enrichment over random):')
    names = list(groups)
    for top_k in args.top_k:
        print(f"\nTop {top_k:,}\n{'beta':>5}" + ''.join(f'{name:>20}' for name in names))
        for beta in args.betas:
            cells = {r['group']: r for r in results if r['beta'] == beta and r['top_k'] == top_k}
            print(f'{beta:>5.1f}' + ''.join(
                f"{cells[g]['hits']:>11,} ({cells[g]['enrichment']:5.1f}x)" for g in names))
    print(f'\nSaved {args.output_dir}/results.json, targets.json and candidate_scores.npz', file=sys.stderr)


def sampled_main(args, atom_ids, targets, total):
    """Estimate the exhaustive test from the targets plus a uniform random sample of sets.

    A set is a hit at top_k when its fused score would rank within the top_k of all
    ``total`` sets; that threshold is the score at rank top_k * m / total of the m random
    sets. Z-scores use the random sample's mean and spread. Hits, expected hits and
    hypergeometric p-values are then computed over ``total`` as in the exhaustive test.
    """
    rng = np.random.default_rng(args.seed)
    pool = np.array(atom_ids)
    target_sets = [tuple(t['atoms']) for t in targets]
    seen = {frozenset(t) for t in target_sets}
    randoms = []
    while len(randoms) < args.sample_candidates:
        draw = np.sort(np.stack([rng.choice(pool, args.k, replace=False)
                                 for _ in range(min(200_000, args.sample_candidates - len(randoms)))]), axis=1)
        for row in map(tuple, draw.tolist()):
            if frozenset(row) not in seen:
                seen.add(frozenset(row))
                randoms.append(row)
    m = len(randoms)
    coherence, unavailability = score_candidates(args, randoms + target_sets)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output_dir / 'candidate_scores_sampled.npz',
                        coherence=coherence, unavailability=unavailability, n_random=m)

    t_unavail = unavailability[m:]
    rows = np.arange(len(targets))
    exact_new = np.array([not t['recurring'] for t in targets], dtype=bool)
    def least_available_third(group):
        ordered = sorted(group, key=lambda i: (t_unavail[i], target_sets[i]))
        return np.array(np.array_split(ordered, 3)[2], dtype=int) if len(ordered) else np.array([], dtype=int)
    groups = {
        'all': rows,
        'recurring': rows[~exact_new],
        'exact_new': rows[exact_new],
        'strictly_novel': rows[np.array([t['strictly_novel'] for t in targets], dtype=bool)],
        'least_available': least_available_third(rows),
        'least_available_new': least_available_third(rows[exact_new]),
    }

    def z(x):
        ref = x[:m]
        sd = ref.std()
        return (x - ref.mean()) / sd if sd > 0 else np.zeros_like(x)
    z_coherence, z_unavailability = z(coherence), z(unavailability)
    results = []
    for beta in args.betas:
        fused = (1 - beta) * z_coherence + beta * z_unavailability
        ref = np.sort(fused[:m])[::-1]
        for top_k in args.top_k:
            rank = top_k * m / total
            threshold = ref[min(int(rank), m - 1)] if rank >= 1 else ref[0] + 1e-9 * (1 - rank)
            selected = fused[m:] >= threshold
            for name, group in groups.items():
                hits = int(selected[group].sum())
                expected = len(group) * top_k / total
                results.append(dict(beta=beta, top_k=top_k, group=name, targets=len(group), hits=hits,
                                    enrichment=hits / expected if expected else 0.0,
                                    p_value=float(hypergeom.sf(hits - 1, total, len(group), top_k)),
                                    sample_rank_of_threshold=rank))

    counts = {name: len(group) for name, group in groups.items()}
    summary = dict(candidates=total, scored_random_sample=m, method='sampled', seed=args.seed,
                   max_venue_year=args.max_venue_year, k=args.k,
                   later_papers=sum(len(t['papers']) for t in targets), targets=counts)
    (args.output_dir / 'targets.json').write_text(json.dumps(targets, indent=1))
    (args.output_dir / 'results.json').write_text(json.dumps(dict(summary=summary, results=results), indent=2))
    print(f"{total:,} candidate sets (estimated from {m:,} random); {counts['all']:,} later targets "
          f"({counts['recurring']:,} recurring, {counts['exact_new']:,} exact-new, "
          f"{counts['strictly_novel']:,} strictly novel)")
    for top_k in args.top_k:
        print(f"\nTop {top_k:,}\n{'beta':>5}" + ''.join(f'{name:>20}' for name in groups))
        for beta in args.betas:
            cells = {r['group']: r for r in results if r['beta'] == beta and r['top_k'] == top_k}
            print(f'{beta:>5.1f}' + ''.join(
                f"{cells[g]['hits']:>11,} ({cells[g]['enrichment']:5.1f}x)" for g in groups))


if __name__ == '__main__':
    main()
