#!/usr/bin/env python3
"""Preprocess the hardware research-paper corpus.

Reads hw_corpus/hw-papers.db (and optionally hw_corpus/no_pdf.jsonl), cleans
title / abstract / keywords text, filters non-research or duplicate entries,
and writes:
  <out-dir>/papers_metadata.jsonl   one JSON object per kept paper
  <out-dir>/hw-papers.db            fresh SQLite DB with the kept papers
  <out-dir>/prep_report.json        counts, drop reasons, cleaning examples

Stdlib only, no network, no LLM calls. Relative paths are resolved against the
directory this script lives in, so it works from any current directory.
"""

import argparse
import datetime
import html
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

FRONT_MATTER_PREFIXES = (
    "preface", "foreword", "editorial", "keynote", "invited talk", "panel",
    "tutorial", "errata", "erratum", "corrigendum", "retraction",
    "message from", "table of contents", "author index", "guest editor",
    "introduction to the special", "correction to", "correction:",
)
# Title fragments that mark non-research items anywhere in the title.
FRONT_MATTER_CONTAINS = (": an isca panel", "panel discussion", "panel session")

# Tags that separate content; replaced by a space so words do not fuse.
BLOCK_TAGS = {
    "p", "br", "div", "li", "ul", "ol", "sec", "title", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "abstract", "list", "list-item",
    "fig", "table", "caption", "article",
}
# Known inline markup (JATS / HTML / MathML). Tags with a namespace prefix
# (jats:p, mml:math) are always treated as markup.
KNOWN_INLINE_TAGS = {
    "sub", "sup", "i", "b", "em", "strong", "italic", "bold", "u", "underline",
    "span", "a", "xref", "inline-formula", "tex-math", "math", "mml", "sc",
    "monospace", "small", "big", "font", "hr", "label", "named-content",
    "styled-content", "ext-link", "email", "supplement", "bold-italic",
}
TAG_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9:_-]*)(?:\s[^<>]*)?/?>")
LABEL_RE = re.compile(
    r"^\s*(?:abstract\s*[:.|\u2014\u2013\-\ufffd\u00b7\u2022]\s*|ABSTRACT\s+)", re.IGNORECASE)
BOILER_RE = re.compile(
    r"©|\(c\)\s*(?:\d{4}|copyright)|\bcopyright\b|\ball rights reserved\b"
    r"|\bpermission to make digital or hard copies\b",
    re.IGNORECASE,
)
MIN_TITLE_KEY_LEN = 20
MIN_ABSTRACT_DEDUP_LEN = 200
NON_ENGLISH_THRESHOLD = 0.30
TRAILING_BOILERPLATE_MAX = 400  # chars; boilerplate longer than this is kept


def _tag_repl(m):
    tok = m.group(0)
    raw_name = m.group(1)
    name = raw_name.lower()
    if ":" in name:  # namespaced JATS / MathML tag
        is_markup = True
    elif tok.startswith("</") or tok.endswith("/>") or "=" in tok:
        is_markup = True
    else:
        is_markup = name in BLOCK_TAGS or name in KNOWN_INLINE_TAGS
    if not is_markup:
        return tok  # e.g. "x<y and y>z" or "p<n> ..." style math, keep it
    base = name.split(":")[-1]
    return " " if base in BLOCK_TAGS else ""


def clean_text(s):
    """Generic cleaning for titles, abstracts and keywords."""
    if not s:
        return ""
    s = html.unescape(s)
    s = TAG_RE.sub(_tag_repl, s)
    s = unicodedata.normalize("NFKC", s)
    # drop control characters except ordinary whitespace (handled below)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Cc" or ch.isspace())
    s = re.sub(r"\s+", " ", s).strip()
    return s


def clean_abstract(s):
    s = clean_text(s)
    s = LABEL_RE.sub("", s, count=1)
    # trailing copyright / license boilerplate near the end of the text
    n = len(s)
    for m in BOILER_RE.finditer(s):
        if m.start() >= n * 0.5 and (n - m.start()) <= TRAILING_BOILERPLATE_MAX:
            s = s[:m.start()].rstrip()
            break
    return s.strip()


def title_key(title):
    return re.sub(r"[^a-z0-9]", "", title.lower())


def is_non_english(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    non_ascii = sum(1 for c in letters if ord(c) > 127)
    return non_ascii / len(letters) > NON_ENGLISH_THRESHOLD


def resolve_author(raw, aliases):
    primary = aliases.get(raw, raw)
    author_id = "dblp:" + primary
    display = re.sub(r"\s\d{4}$", "", primary)
    return author_id, display


def load_json(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        # dblp_aliases.json was written with the Windows ANSI codepage by the
        # original build script; cp1252 reproduces the names stored in hw-papers.db.
        text = raw.decode("cp1252")
    return json.loads(text)


def iter_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def build_candidate_index(path, wanted_keys):
    """Stream dblp_candidates.jsonl and keep kind + authors for wanted keys."""
    index = {}
    for rec in iter_jsonl(path):
        key = rec.get("key")
        if key in wanted_keys:
            index[key] = (rec.get("kind"), rec.get("authors") or [])
    return index


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workdir", default="hw_corpus")
    ap.add_argument("--out-dir", default="hw_corpus/prepared")
    ap.add_argument("--include-no-pdf", action="store_true",
                    help="also add papers from no_pdf.jsonl (authors via dblp_candidates.jsonl)")
    ap.add_argument("--min-abstract-chars", type=int, default=80)
    args = ap.parse_args()

    def resolve(p):
        p = Path(p)
        return p if p.is_absolute() else SCRIPT_DIR / p

    wd = resolve(args.workdir)
    out = resolve(args.out_dir)
    db_path = wd / "hw-papers.db"
    if not db_path.exists():
        sys.exit(f"missing input database: {db_path}")
    out.mkdir(parents=True, exist_ok=True)
    this_year = datetime.date.today().year

    # ------------------------------------------------------------------ load
    src = sqlite3.connect(str(db_path))
    src.row_factory = sqlite3.Row
    schema_sql = [r[0] for r in src.execute(
        "SELECT sql FROM sqlite_master WHERE type IN ('table','index') AND sql IS NOT NULL "
        "AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name")]
    src_authors = {r["author_id"]: dict(r) for r in src.execute("SELECT * FROM authors")}
    db_paper_rows = [dict(r) for r in src.execute("SELECT * FROM papers ORDER BY paper_id")]
    db_pa = defaultdict(list)
    for r in src.execute("SELECT paper_id, author_id, author_position FROM paper_authors "
                         "ORDER BY paper_id, author_position, author_id"):
        db_pa[r["paper_id"]].append((r["author_id"], r["author_position"]))
    src.close()

    dropped = Counter()
    drop_examples = defaultdict(list)
    skipped_existing = 0
    cleaned_examples = []
    total_in = len(db_paper_rows)

    # Candidate records: dict with fields + the author list (author_id, display, position)
    candidates = []
    db_ids = {r["paper_id"] for r in db_paper_rows}

    def make_candidate(rec, source):
        raw_abs = rec.get("abstract") or ""
        title = clean_text(rec.get("title") or "")
        abstract = clean_abstract(raw_abs)
        keywords = clean_text(rec.get("keywords") or "")
        if raw_abs and clean_text(raw_abs) != abstract and len(cleaned_examples) < 200:
            cleaned_examples.append({"paper_id": rec["paper_id"], "before": raw_abs, "after": abstract})
        return {
            "paper_id": rec["paper_id"], "title": title, "abstract": abstract,
            "keywords": keywords, "conference": rec.get("conference") or "",
            "venue_year": int(rec["venue_year"]), "venue_track": rec.get("venue_track") or "",
            "pdf_url": rec.get("pdf_url") or "",
            "openreview_url": rec.get("openreview_url"), "created_at": rec.get("created_at"),
            "source": source,
        }

    # DB papers
    for r in db_paper_rows:
        candidates.append(make_candidate(r, "db"))

    # no_pdf papers
    if args.include_no_pdf:
        nopdf_path = wd / "no_pdf.jsonl"
        cand_path = wd / "dblp_candidates.jsonl"
        aliases = load_json(wd / "dblp_aliases.json")
        seen_nopdf_keys = set()
        nopdf_records = []
        for rec in iter_jsonl(nopdf_path):
            key = rec.get("key")
            if not key or key in seen_nopdf_keys:
                continue
            seen_nopdf_keys.add(key)
            nopdf_records.append(rec)
        cand_index = build_candidate_index(cand_path, {r["key"] for r in nopdf_records})
        for rec in nopdf_records:
            key = rec["key"]
            pid = key.replace("/", "__")
            if pid in db_ids:
                skipped_existing += 1
                continue
            kind, raw_authors = cand_index.get(key, (None, []))
            if not kind:
                kind = "conference" if key.startswith("conf/") else "journal"
            c = make_candidate({
                "paper_id": pid, "title": rec.get("title"), "abstract": rec.get("abstract"),
                "keywords": "", "conference": rec.get("venue"),
                "venue_year": rec.get("year"), "venue_track": kind,
                "openreview_url": None, "created_at": None,
            }, "no_pdf")
            c["authors_raw"] = raw_authors
            candidates.append(c)

    # ------------------------------------------------------- filter (ordered)
    survivors = []
    for c in candidates:
        if len(c["abstract"]) < args.min_abstract_chars:
            reason = "abstract_too_short"
        elif (c["title"].lower().lstrip().startswith(FRONT_MATTER_PREFIXES)
              or any(f in c["title"].lower() for f in FRONT_MATTER_CONTAINS)):
            reason = "front_back_matter_title"
        elif is_non_english(c["abstract"]):
            reason = "non_english_abstract"
        else:
            survivors.append(c)
            continue
        dropped[reason] += 1
        if len(drop_examples[reason]) < 3:
            drop_examples[reason].append(c["paper_id"] + " | " + c["title"][:100])

    # Deterministic order: earliest year first, then paper_id
    survivors.sort(key=lambda c: (c["venue_year"], c["paper_id"]))

    # --------------------------------------------------- duplicate titles
    by_title = defaultdict(list)
    no_key = []
    for c in survivors:
        k = title_key(c["title"])
        if len(k) >= MIN_TITLE_KEY_LEN:
            by_title[k].append(c)
        else:
            no_key.append(c)
    removed_ids = set()
    for k, group in by_title.items():
        if len(group) < 2:
            continue
        # earliest year wins; on a tie the longer abstract wins
        winner = min(group, key=lambda c: (c["venue_year"], -len(c["abstract"]), c["paper_id"]))
        for c in group:
            if c is not winner:
                removed_ids.add(c["paper_id"])
                dropped["duplicate_title"] += 1
                if len(drop_examples["duplicate_title"]) < 3:
                    drop_examples["duplicate_title"].append(
                        f"{c['paper_id']} dup of {winner['paper_id']} | {c['title'][:100]}")
    survivors = [c for c in survivors if c["paper_id"] not in removed_ids]

    # ------------------------------------------------- duplicate abstracts
    seen_abs = {}
    removed_ids = set()
    for c in survivors:  # already ordered: first occurrence is kept
        a = c["abstract"]
        if len(a) < MIN_ABSTRACT_DEDUP_LEN:
            continue
        if a in seen_abs:
            removed_ids.add(c["paper_id"])
            dropped["duplicate_abstract"] += 1
            if len(drop_examples["duplicate_abstract"]) < 3:
                drop_examples["duplicate_abstract"].append(
                    f"{c['paper_id']} dup of {seen_abs[a]} | {c['title'][:100]}")
        else:
            seen_abs[a] = c["paper_id"]
    kept = [c for c in survivors if c["paper_id"] not in removed_ids]

    # ------------------------------------------------------ resolve authors
    authors_db = {}  # author_id -> (display_name, email)
    for aid, row in src_authors.items():
        authors_db[aid] = (row.get("display_name"), row.get("email"))
    aliases = load_json(wd / "dblp_aliases.json") if args.include_no_pdf else {}

    kept_authors = {}  # paper_id -> list of (author_id, position)
    for c in kept:
        if c["source"] == "db":
            lst = list(db_pa.get(c["paper_id"], []))
            kept_authors[c["paper_id"]] = lst
        else:
            lst, seen = [], set()
            for pos, raw in enumerate(c.get("authors_raw", [])):
                aid, display = resolve_author(raw, aliases)
                if aid in seen:
                    continue
                seen.add(aid)
                lst.append((aid, pos))
                if aid not in authors_db:
                    authors_db[aid] = (display, None)
            kept_authors[c["paper_id"]] = lst

    referenced = {aid for lst in kept_authors.values() for aid, _ in lst}
    for aid in referenced:
        if aid not in authors_db:  # should not happen; keep FK integrity
            authors_db[aid] = (re.sub(r"\s\d{4}$", "", aid.split(":", 1)[-1]), None)

    # ------------------------------------------------------- write JSONL
    jsonl_path = out / "papers_metadata.jsonl"
    author_counts = []
    with open(jsonl_path, "w", encoding="utf-8", newline="\n") as f:
        for c in kept:
            auth = [{"author_id": aid, "display_name": authors_db[aid][0], "position": pos}
                    for aid, pos in sorted(kept_authors[c["paper_id"]], key=lambda x: x[1])]
            author_counts.append(len(auth))
            obj = {
                "paper_id": c["paper_id"], "title": c["title"], "abstract": c["abstract"],
                "keywords": c["keywords"], "conference": c["conference"],
                "venue_year": c["venue_year"], "venue_track": c["venue_track"],
                "authors": auth, "has_abstract": True,
            }
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    # ----------------------------------------------------------- write DB
    db_out = out / "hw-papers.db"
    if db_out.exists():
        db_out.unlink()
    dst = sqlite3.connect(str(db_out))
    for stmt in schema_sql:
        dst.execute(stmt)
    kept_db = [c for c in kept if c["source"] == "db"]
    kept_nopdf = [c for c in kept if c["source"] == "no_pdf"]
    for c in kept_db:
        dst.execute(
            "INSERT INTO papers (paper_id,title,abstract,keywords,pdf_url,conference,venue_year,"
            "venue_track,openreview_url,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (c["paper_id"], c["title"], c["abstract"], c["keywords"] or None,
             c["pdf_url"], c["conference"], c["venue_year"], c["venue_track"],
             c["openreview_url"], c["created_at"]))
    for c in kept_nopdf:
        dst.execute(
            "INSERT INTO papers (paper_id,title,abstract,keywords,pdf_url,conference,venue_year,"
            "venue_track) VALUES (?,?,?,?,?,?,?,?)",
            (c["paper_id"], c["title"], c["abstract"], c["keywords"] or None, "",
             c["conference"], c["venue_year"], c["venue_track"]))
    for aid in sorted(referenced):
        dst.execute("INSERT INTO authors (author_id,display_name,email) VALUES (?,?,?)",
                    (aid, authors_db[aid][0], authors_db[aid][1]))
    for c in kept:
        for aid, pos in kept_authors[c["paper_id"]]:
            dst.execute("INSERT INTO paper_authors (paper_id,author_id,author_position) VALUES (?,?,?)",
                        (c["paper_id"], aid, pos))
    dst.commit()
    dst.close()

    # -------------------------------------------------------------- report
    by_year = Counter(c["venue_year"] for c in kept)
    by_track = Counter(c["venue_track"] for c in kept)
    per_author = Counter(aid for lst in kept_authors.values() for aid, _ in lst)
    future = sum(1 for c in kept if c["venue_year"] > this_year)
    examples = []
    for ex in cleaned_examples:
        if ex["paper_id"] in {c["paper_id"] for c in kept} and len(examples) < 5:
            examples.append({"paper_id": ex["paper_id"],
                             "before": ex["before"][:300], "after": ex["after"][:300]})
    report = {
        "options": {"include_no_pdf": args.include_no_pdf,
                    "min_abstract_chars": args.min_abstract_chars},
        "papers_in": len(candidates),
        "papers_in_db": total_in,
        "papers_in_no_pdf_added": len(candidates) - total_in,
        "no_pdf_skipped_already_in_db": skipped_existing,
        "papers_kept": len(kept),
        "papers_dropped": sum(dropped.values()),
        "dropped_by_reason": dict(sorted(dropped.items())),
        "kept_by_venue_year": {str(k): v for k, v in sorted(by_year.items())},
        "kept_by_venue_track": dict(sorted(by_track.items())),
        "kept_by_source": dict(Counter(c["source"] for c in kept)),
        "authors": len(referenced),
        "authors_with_2plus_papers": sum(1 for n in per_author.values() if n >= 2),
        "mean_authors_per_paper": round(sum(author_counts) / max(len(author_counts), 1), 3),
        "future_year_papers": future,
        "current_year": this_year,
        "cleaning_examples": examples,
        "drop_examples": dict(drop_examples),
    }
    (out / "prep_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                          encoding="utf-8")

    print(f"Input papers: {len(candidates):,} (DB {total_in:,}"
          f"{f', no_pdf added {len(candidates) - total_in:,}' if args.include_no_pdf else ''})")
    print(f"Kept: {len(kept):,}   Dropped: {sum(dropped.values()):,}")
    for reason, n in sorted(dropped.items(), key=lambda x: -x[1]):
        print(f"  dropped {reason:24s} {n:7,}")
    print(f"Papers: {len(kept):,}   Authors: {len(referenced):,}   "
          f"Future-year papers: {future:,}")
    print(f"Wrote {jsonl_path}\n      {db_out}\n      {out / 'prep_report.json'}")


if __name__ == "__main__":
    main()
