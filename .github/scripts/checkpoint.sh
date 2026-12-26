#!/usr/bin/env bash
# Save finished papers to the repository. Safe to run while atomization is still going.
#
# Never merges: it copies papers the remote does not have yet into a fresh worktree of the
# latest remote branch, commits there and pushes. If two runs finished the same paper, the
# version already on the remote wins, so no conflict can arise. The running pipeline's own
# working tree is never touched.
set -u
branch="${GITHUB_REF_NAME:-main}"
repo="${GITHUB_WORKSPACE:-$PWD}"
src="$repo/hw_runs/main/papers"

for attempt in 1 2 3 4 5; do
  wt="$(mktemp -d)/wt"
  if ! git -C "$repo" fetch -q origin "$branch"; then sleep 15; continue; fi
  git -C "$repo" worktree add -q --detach "$wt" FETCH_HEAD
  dest="$wt/hw_runs/main/papers"
  mkdir -p "$dest"
  added=0
  for d in "$src"/*/; do
    name="$(basename "$d")"
    [ -f "$d/refined_ideas.json" ] || continue            # unfinished paper
    [ -f "$dest/$name/refined_ideas.json" ] && continue   # remote already has it
    grep -lq '^<<<<<<< \|^>>>>>>> ' "$d"/*.json 2>/dev/null && continue
    mkdir -p "$dest/$name" && cp "$d"/*.json "$dest/$name/" && added=$((added + 1))
  done
  [ -f "$src/summary.json" ] && cp "$src/summary.json" "$dest/summary.json"
  # Progress log: keep the remote's lines and append this run's new ones.
  if [ -f "$src/progress.jsonl" ]; then
    touch "$dest/progress.jsonl"
    grep -vxF -f "$dest/progress.jsonl" "$src/progress.jsonl" >> "$dest/progress.jsonl" || true
  fi
  git -C "$wt" add hw_runs/main/papers
  if git -C "$wt" diff --cached --quiet; then
    echo "checkpoint: nothing new"; git -C "$repo" worktree remove --force "$wt"; exit 0
  fi
  n=$(ls "$dest"/*/refined_ideas.json | wc -l)
  git -C "$wt" -c user.name="github-actions[bot]" \
    -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
    commit -q -m "Atomize: $n papers done"
  if git -C "$wt" push -q origin "HEAD:$branch"; then
    echo "checkpoint: pushed $added new papers, $n done"
    git -C "$repo" worktree remove --force "$wt"; exit 0
  fi
  echo "checkpoint: remote moved on; retrying"   # just start again from the new tip
  git -C "$repo" worktree remove --force "$wt"
  sleep 10
done
echo "checkpoint: push failed"; exit 1
