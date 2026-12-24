
import sqlite3
import json
import random
from pathlib import Path
from collections import defaultdict

DB_PATH = Path("hw_corpus/hw-papers.db")
OUT_DIR = Path("hw_corpus/metadata_atomization")

OUT_DIR.mkdir(parents=True, exist_ok=True)

random.seed(42)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row

# Load author relationships.
authors_by_paper = defaultdict(list)

for row in conn.execute("""
    SELECT
        pa.paper_id,
        pa.author_id,
        pa.author_position,
        a.display_name
    FROM paper_authors pa
    JOIN authors a ON a.author_id = pa.author_id
    ORDER BY pa.paper_id, pa.author_position
"""):
    authors_by_paper[row["paper_id"]].append({
        "author_id": row["author_id"],
        "display_name": row["display_name"],
        "position": row["author_position"]
    })

# Export metadata without PDF URLs.
papers = []

for row in conn.execute("""
    SELECT
        paper_id,
        title,
        abstract,
        keywords,
        conference,
        venue_year,
        venue_track
    FROM papers
    ORDER BY venue_year, paper_id
"""):
    paper = dict(row)

    paper["abstract"] = paper["abstract"] or ""
    paper["keywords"] = paper["keywords"] or ""
    paper["authors"] = authors_by_paper.get(
        paper["paper_id"], []
    )

    paper["has_abstract"] = bool(
        paper["abstract"].strip()
    )

    papers.append(paper)

conn.close()

# Save complete metadata corpus.
all_path = OUT_DIR / "papers_metadata.jsonl"

with open(all_path, "w", encoding="utf-8") as f:
    for paper in papers:
        f.write(json.dumps(paper, ensure_ascii=False) + "\n")

# Only papers with abstracts are suitable for the initial
# metadata-based atomization pilot.
eligible = [
    p for p in papers
    if p["has_abstract"]
    and len(p["abstract"].strip()) >= 80
]

# Sample across publication eras.
eras = [
    (2000, 2009, 20),
    (2010, 2016, 20),
    (2017, 2021, 25),
    (2022, 2026, 35)
]

pilot = []
selected_ids = set()

for start, end, quota in eras:
    group = [
        p for p in eligible
        if start <= p["venue_year"] <= end
    ]

    chosen = random.sample(
        group, min(quota, len(group))
    )

    pilot.extend(chosen)
    selected_ids.update(p["paper_id"] for p in chosen)

# Fill any remaining places if an era had too few papers.
remaining = [
    p for p in eligible
    if p["paper_id"] not in selected_ids
]

if len(pilot) < 100:
    extra = random.sample(
        remaining,
        min(100 - len(pilot), len(remaining))
    )
    pilot.extend(extra)

pilot_path = OUT_DIR / "pilot_100.jsonl"

with open(pilot_path, "w", encoding="utf-8") as f:
    for paper in pilot:
        f.write(json.dumps(paper, ensure_ascii=False) + "\n")

print("========== EXPORT COMPLETE ==========")
print(f"Total papers: {len(papers):,}")
print(f"Papers with abstracts: {sum(p['has_abstract'] for p in papers):,}")
print(f"Papers without abstracts: {sum(not p['has_abstract'] for p in papers):,}")
print(f"Eligible for atomization: {len(eligible):,}")
print(f"Pilot papers: {len(pilot):,}")

print("\nPilot distribution:")
for start, end, _ in eras:
    count = sum(
        start <= p["venue_year"] <= end
        for p in pilot
    )
    print(f"{start}-{end}: {count}")

print("\nFiles created:")
print(all_path)
print(pilot_path)
