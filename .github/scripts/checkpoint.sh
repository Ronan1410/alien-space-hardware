#!/usr/bin/env bash
# Commit and push the atomized papers. Safe to run while atomization is still going:
# papers are written with write-then-rename, and half-written *.tmp files are ignored.
set -u
branch="${GITHUB_REF_NAME:-main}"
cd "${GITHUB_WORKSPACE:-.}"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add hw_runs/main/papers
if git diff --cached --quiet; then echo "checkpoint: nothing new to commit"; exit 0; fi
n=$(ls hw_runs/main/papers/*/refined_ideas.json | wc -l)
git commit -q -m "Atomize: $n papers done"
for i in 1 2 3; do
  if git push -q origin "HEAD:$branch"; then echo "checkpoint: pushed, $n papers done"; exit 0; fi
  # Someone else pushed meanwhile; replay this commit on top (rare: runs never overlap).
  git pull -q --rebase --autostash origin "$branch" || true
  sleep 10
done
echo "checkpoint: push failed"; exit 1
