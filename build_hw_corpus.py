#!/usr/bin/env python3
"""Build a computer-hardware paper corpus for alien-space-of-science.

Output (in --workdir):
  hw-papers.db   SQLite in the repo's schema (papers / authors / paper_authors)
  papers.tsv     paper_id<TAB>pdf_url   -> input for `python alien.py atomize`
  no_pdf.jsonl   papers dropped for lack of a PDF link (title + abstract kept)

Stages (each resumable; `all` runs them in order):
  download   fetch dblp.xml.gz + dblp.dtd and unpack
  arxiv      list arXiv cs.AR papers (id, title, abstract) via the arXiv API
  dblp       stream the DBLP dump, keep papers from hardware venues
  openalex   look papers up by DOI: abstract, keywords, open-access PDF links
  build      merge everything, write the SQLite DB + TSV + stats

Requires: pip install requests lxml
OpenAlex needs a free API key: set OPENALEX_API_KEY or pass --openalex-key.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import html.entities
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

UA = "hw-corpus-builder/1.0"
DBLP_XML_URL = "https://dblp.org/xml/dblp.xml.gz"
DBLP_DTD_URL = "https://dblp.org/xml/dblp.dtd"
OPENALEX_URL = "https://api.openalex.org/works"
ARXIV_API = "https://export.arxiv.org/api/query"

# Same schema as crawlers/db/schema.py in the repo.
SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    paper_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    abstract TEXT,
    keywords TEXT,
    pdf_url TEXT NOT NULL,
    conference TEXT,
    venue_year INTEGER NOT NULL,
    venue_track TEXT,
    openreview_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS authors (
    author_id TEXT PRIMARY KEY,
    display_name TEXT,
    email TEXT
);
CREATE TABLE IF NOT EXISTS paper_authors (
    paper_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    author_position INTEGER,
    PRIMARY KEY (paper_id, author_id),
    FOREIGN KEY (paper_id) REFERENCES papers(paper_id),
    FOREIGN KEY (author_id) REFERENCES authors(author_id)
);
CREATE INDEX IF NOT EXISTS idx_paper_authors_author ON paper_authors(author_id);
CREATE INDEX IF NOT EXISTS idx_paper_authors_paper ON paper_authors(paper_id);
CREATE INDEX IF NOT EXISTS idx_papers_conference ON papers(conference);
CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(venue_year);
CREATE INDEX IF NOT EXISTS idx_papers_track ON papers(venue_track);
CREATE INDEX IF NOT EXISTS idx_authors_name ON authors(display_name);
"""

# ---------------------------------------------------------------------------
# Venues: DBLP stream keys (conf/<x>, journals/<x>). A key that matches nothing
# is harmless; the dblp stage reports streams with zero hits so you can fix them.
# ---------------------------------------------------------------------------
CORE_CONF = (
    # architecture / microarchitecture / systems-for-hardware
    "isca micro hpca asplos pact ics cgo cf ipps hotchips hoti nocs iiswc ispass "
    "memsys mlsys dsn cases emsoft codes dsd hpec nanoarch "
    # EDA / design / test
    "dac iccad date aspdac iccd islped isqed glvlsi isvlsi vlsid arith asap async "
    "ispd mlcad itc vts ets dft ats socc "
    # FPGA / reconfigurable
    "fpga fccm fpl fpt reconfig"
).split()
CORE_JOURNALS = (
    "taco cal micro tcad tvlsi tc tecs todaes trets jetc dt integration mam jsa "
    "sigarch jetta jolpe mj vlsisp"
).split()
CIRCUITS = ["conf/" + k for k in "iscas isscc vlsic mwscas cicc esscirc".split()] + [
    "journals/" + k for k in "jssc tcas tcas1 tcas2".split()
]
HPC = ["conf/" + k for k in "sc cluster ccgrid ppopp hpdc".split()] + [
    "journals/" + k for k in "tpds jpdc ijhpca parco".split()
]


def default_streams(include_circuits: bool, include_hpc: bool) -> set[str]:
    s = {"conf/" + k for k in CORE_CONF} | {"journals/" + k for k in CORE_JOURNALS}
    if include_circuits:
        s |= set(CIRCUITS)
    if include_hpc:
        s |= set(HPC)
    return s


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
ARXIV_KEY = re.compile(r"^journals/corr/abs-(?:(\d{4})-(\d{4,5})|cs-(\d{7}))(?:v\d+)?$")
DOI_EE = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\..+)$", re.I)
PAGES = re.compile(r"^(?:\d+:)?(\d+)-(?:\d+:)?(\d+)$")
JUNK_PREFIX = (
    "preface", "foreword", "welcome", "message from", "keynote", "invited talk",
    "invited paper", "panel", "tutorial", "workshop", "author index", "subject index",
    "index", "program committee", "organizing committee", "committee", "reviewers",
    "front matter", "back matter", "cover", "contents", "table of contents",
    "editorial", "editor's", "editors'", "guest editor", "special issue",
    "special section", "in memoriam", "call for", "list of", "errata", "erratum",
    "corrigendum", "introduction to the special", "introduction to special",
    "message from the", "letter from",
)


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())


def page_count(p: str | None) -> int | None:
    m = PAGES.match(p.strip()) if p else None
    if not m:
        return None
    n = int(m[2]) - int(m[1]) + 1
    return n if n > 0 else None


def is_junk_title(t: str) -> bool:
    tl = t.lower().strip()
    return len(tl) < 15 or tl.startswith(JUNK_PREFIX)


def arxiv_id_from_key(key: str) -> str | None:
    m = ARXIV_KEY.match(key)
    if not m:
        return None
    return f"{m.group(1)}.{m.group(2)}" if m.group(1) else f"cs/{m.group(3)}"


def etext(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


def read_jsonl(path: Path):
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def get_json(session: requests.Session, url: str, params: dict, retries: int = 8):
    for i in range(retries):
        try:
            r = session.get(url, params=params, timeout=90)
        except requests.RequestException as e:  # connection resets, timeouts, broken chunked reads
            print(f"  network hiccup ({type(e).__name__}); retrying in {min(60, 3 * 2 ** i)}s")
            time.sleep(min(60, 3 * 2 ** i))
            continue
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:  # truncated / garbled body
                time.sleep(min(60, 2 ** i))
                continue
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(min(60, 2 ** i))
            continue
        if r.status_code in (401, 402, 403):
            raise SystemExit(f"OpenAlex refused the request ({r.status_code}): {r.text[:200]}\n"
                             "Check your API key / daily budget, then re-run to resume.")
        r.raise_for_status()
    raise SystemExit("OpenAlex kept failing (network, rate limit or outage). "
                     "Re-run the same command later; progress is saved.")


# ---------------------------------------------------------------------------
# stage: download
# ---------------------------------------------------------------------------
def stage_download(wd: Path):
    for url, name in ((DBLP_DTD_URL, "dblp.dtd"), (DBLP_XML_URL, "dblp.xml.gz")):
        dest = wd / name
        if dest.exists():
            continue
        print(f"downloading {url}")
        tmp = dest.with_suffix(dest.suffix + ".part")
        with requests.get(url, stream=True, timeout=60, headers={"User-Agent": UA}) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        tmp.rename(dest)
    xml = wd / "dblp.xml"
    if not xml.exists():
        print("unpacking dblp.xml.gz (a few GB)...")
        with gzip.open(wd / "dblp.xml.gz", "rb") as src, open(xml, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)


# ---------------------------------------------------------------------------
# stage: arxiv (cs.AR id list + abstracts)
# ---------------------------------------------------------------------------
class ArxivUnavailable(Exception):
    pass


def stage_arxiv(wd: Path, first_year: int = 1991, metadata_path: str | None = None):
    out = wd / "arxiv_cs_ar.jsonl"
    if out.exists():
        print(f"{out} exists, skipping (delete it to refetch)")
        return
    tmp = out.with_suffix(".part")

    # Offline route: Kaggle's "arxiv-metadata-oai-snapshot.json" (one JSON object per line).
    if metadata_path:
        n = 0
        with open(metadata_path, encoding="utf-8") as src, open(tmp, "w", encoding="utf-8") as f:
            for line in src:
                if "cs.AR" not in line:  # cheap pre-filter before parsing
                    continue
                r = json.loads(line)
                if "cs.AR" not in (r.get("categories") or "").split():
                    continue
                f.write(json.dumps(dict(
                    arxiv_id=re.sub(r"v\d+$", "", r["id"]),
                    title=" ".join((r.get("title") or "").split()),
                    abstract=" ".join((r.get("abstract") or "").split()),
                ), ensure_ascii=False) + "\n")
                n += 1
        tmp.rename(out)
        print(f"{n:,} cs.AR papers read from {metadata_path}")
        return

    ns = {"a": "http://www.w3.org/2005/Atom", "os": "http://a9.com/-/spec/opensearch/1.1/"}
    s = requests.Session()
    s.headers["User-Agent"] = f"{UA} (research use)"
    n = 0
    with open(tmp, "w", encoding="utf-8") as f:
        for year in range(first_year, datetime.date.today().year + 1):
            start = 0
            while True:
                q = f"cat:cs.AR AND submittedDate:[{year}01010000 TO {year}12312359]"
                params = dict(search_query=q, start=start, max_results=500,
                              sortBy="submittedDate", sortOrder="ascending")
                r = None
                for attempt in range(6):
                    try:
                        r = s.get(ARXIV_API, params=params, timeout=120)
                    except requests.RequestException as e:
                        print(f"  arXiv network error: {e}")
                        r = None
                    else:
                        if r.status_code == 200:
                            break
                        print(f"  arXiv HTTP {r.status_code}: {r.text[:120]!r}")
                    wait = int(r.headers.get("Retry-After", 0)) if r is not None and \
                        r.headers.get("Retry-After", "").isdigit() else 0
                    time.sleep(max(wait, 30 * 2 ** attempt))  # 30s, 60s, 120s, ... 16 min
                else:
                    raise ArxivUnavailable(
                        f"arXiv API kept failing for {year} (last status: "
                        f"{r.status_code if r is not None else 'no response'}).")
                root = ET.fromstring(r.content)
                total = int(root.findtext("os:totalResults", "0", ns))
                entries = root.findall("a:entry", ns)
                for e in entries:
                    full = e.findtext("a:id", "", ns)
                    aid = re.sub(r"v\d+$", "", full.split("/abs/")[-1])
                    f.write(json.dumps(dict(
                        arxiv_id=aid,
                        title=" ".join((e.findtext("a:title", "", ns)).split()),
                        abstract=" ".join((e.findtext("a:summary", "", ns)).split()),
                    ), ensure_ascii=False) + "\n")
                    n += 1
                start += len(entries)
                time.sleep(5)  # well under arXiv's 1 request / 3 s guideline
                if not entries or start >= total:
                    break
            print(f"  arXiv cs.AR {year}: running total {n}")
    tmp.rename(out)


# ---------------------------------------------------------------------------
# stage: dblp
# ---------------------------------------------------------------------------
ENTITY_DECL = re.compile(r'<!ENTITY\s+([A-Za-z0-9_.-]+)\s+"&#(\d+);"\s*>')
XML_PREDEFINED = {b"amp", b"lt", b"gt", b"quot", b"apos"}


def load_entities(dtd_path: Path) -> dict[bytes, bytes]:
    """Entity name -> decimal code. Read with a regex so a DTD that libxml2 chokes on is harmless."""
    ents: dict[bytes, bytes] = {}
    if dtd_path.exists():
        txt = dtd_path.read_text(encoding="latin-1", errors="replace")
        for name, code in ENTITY_DECL.findall(txt):
            ents[name.encode()] = code.encode()
    for name, cp in html.entities.name2codepoint.items():  # fallback: HTML/Latin-1 names
        ents.setdefault(name.encode(), str(cp).encode())
    return ents


class DblpStream:
    """File-like wrapper around dblp.xml for lxml: drops the DOCTYPE (so no DTD is loaded)
    and rewrites named entities such as &uuml; into numeric references."""

    PAT = re.compile(rb"&([A-Za-z][A-Za-z0-9_.-]*);")

    def __init__(self, path: Path, ents: dict[bytes, bytes], chunk: int = 1 << 20):
        self.f = open(path, "rb")
        self.ents, self.chunk = ents, chunk
        self.out, self.carry = b"", b""
        self.first, self.eof = True, False

    def _sub(self, m):
        name = m.group(1)
        if name in XML_PREDEFINED:
            return m.group(0)
        code = self.ents.get(name)
        return b"&#" + code + b";" if code else b" "  # unknown entity -> space

    def _fill(self):
        raw = self.f.read(self.chunk)
        data = self.carry + raw
        self.carry = b""
        if raw:
            i = data.rfind(b"&")  # do not cut an entity in half
            if i != -1 and b";" not in data[i:] and len(data) - i < 40:
                data, self.carry = data[:i], data[i:]
        else:
            self.eof = True
        if self.first and data:
            data = re.sub(rb"<!DOCTYPE[^>]*>", b"", data, count=1)
            self.first = False
        self.out += self.PAT.sub(self._sub, data)

    def read(self, n: int = -1) -> bytes:
        want = n if n and n > 0 else 1 << 16
        while len(self.out) < want and not self.eof:
            self._fill()
        if n is None or n < 0:
            data, self.out = self.out, b""
        else:
            data, self.out = self.out[:n], self.out[n:]
        return data


def stage_dblp(wd: Path, streams: set[str], min_year: int, min_pages: int):
    from lxml import etree

    xml = wd / "dblp.xml"
    if not xml.exists():
        raise SystemExit(f"{xml} not found; run the download stage first")
    arxiv_ids = {r["arxiv_id"] for r in read_jsonl(wd / "arxiv_cs_ar.jsonl")}
    print(f"arXiv cs.AR ids loaded: {len(arxiv_ids)}")

    aliases: dict[str, str] = {}
    counts: Counter = Counter()
    out = open(wd / "dblp_candidates.jsonl", "w", encoding="utf-8")
    seen = 0
    # We do not let libxml2 load dblp.dtd (newer DTDs trip its parser); entities are rewritten instead.
    stream = DblpStream(xml, load_entities(wd / "dblp.dtd"))
    ctx = etree.iterparse(stream, events=("end",), tag=("article", "inproceedings", "www"),
                          huge_tree=True)
    for _, el in ctx:
        seen += 1
        if seen % 500_000 == 0:
            print(f"  scanned {seen:,} records, kept {sum(counts.values()):,}")
        key = el.get("key", "")
        try:
            if el.tag == "www":
                if key.startswith("homepages/"):
                    names = [etext(a) for a in el.findall("author")]
                    names = [n for n in names if n]
                    for alias in names[1:]:  # first name is the primary one
                        aliases[alias] = names[0]
                continue

            parts = key.split("/")
            stream = "/".join(parts[:2])
            arxiv_id = None
            if stream == "journals/corr":
                arxiv_id = arxiv_id_from_key(key)
                if not arxiv_id or arxiv_id not in arxiv_ids:
                    continue
            elif stream not in streams:
                continue

            title = etext(el.find("title")).rstrip(".")
            year_txt = el.findtext("year") or ""
            if not year_txt.isdigit() or int(year_txt) < min_year or is_junk_title(title):
                continue
            pc = page_count(el.findtext("pages"))
            if arxiv_id is None and pc is not None and pc < min_pages:
                continue

            doi = None
            for ee in el.findall("ee"):
                m = DOI_EE.match((ee.text or "").strip())
                if m:
                    doi = m.group(1).lower()
                    break
            authors = [etext(a) for a in el.findall("author")]
            authors = [a for a in authors if a]

            kind = "preprint" if arxiv_id else ("journal" if parts[0] == "journals" else "conference")
            out.write(json.dumps(dict(
                key=key, stream=stream, kind=kind, year=int(year_txt), title=title,
                authors=authors, doi=doi, arxiv_id=arxiv_id, pages=pc,
            ), ensure_ascii=False) + "\n")
            counts[stream] += 1
        finally:
            el.clear()
            while el.getprevious() is not None:
                del el.getparent()[0]
    out.close()
    (wd / "dblp_aliases.json").write_text(json.dumps(aliases, ensure_ascii=False))
    (wd / "dblp_stream_counts.json").write_text(json.dumps(counts, indent=1))

    print(f"kept {sum(counts.values()):,} candidate papers; {len(aliases):,} author aliases")
    missing = sorted(s for s in streams if counts[s] == 0)
    if missing:
        print("streams with ZERO hits (wrong DBLP key, or nothing in range) - check on dblp.org:")
        print("  " + ", ".join(missing))


# ---------------------------------------------------------------------------
# stage: openalex
# ---------------------------------------------------------------------------
def abstract_from_inverted(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def pdf_candidates(work: dict) -> list[str]:
    cands: list[str] = []
    for loc in work.get("locations") or []:
        pdf = loc.get("pdf_url")
        if not pdf:
            m = re.search(r"arxiv\.org/abs/([^\s?#]+)", loc.get("landing_page_url") or "")
            if m:
                pdf = f"https://arxiv.org/pdf/{m.group(1)}"
        if pdf and pdf not in cands:
            cands.append(pdf)
    cands.sort(key=lambda u: 0 if "arxiv.org" in u else 1)  # arXiv links download reliably
    return cands


def stage_openalex(wd: Path, api_key: str | None, mailto: str | None, batch: int = 50):
    if not api_key:
        raise SystemExit("OpenAlex needs a free API key: set OPENALEX_API_KEY or use --openalex-key "
                         "(create one at openalex.org/settings/api)")
    out_path, q_path = wd / "openalex.jsonl", wd / "openalex_queried.txt"
    queried = set(q_path.read_text().split()) if q_path.exists() else set()
    todo, seen = [], set()
    for r in read_jsonl(wd / "dblp_candidates.jsonl"):
        d = r.get("doi")
        # commas and pipes break OpenAlex's filter syntax; those few DOIs are skipped
        if d and d not in queried and d not in seen and "," not in d and "|" not in d:
            todo.append(d)
            seen.add(d)
    print(f"{len(todo):,} DOIs to look up ({len(queried):,} already done)")

    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {api_key}"
    s.headers["User-Agent"] = f"{UA} (mailto:{mailto})" if mailto else UA
    select = "doi,abstract_inverted_index,keywords,locations"

    def fetch(dois: list[str]) -> list[dict]:
        params = dict(filter="doi:" + "|".join(dois), per_page=100, select=select)
        try:
            return get_json(s, OPENALEX_URL, params).get("results", [])
        except requests.HTTPError:
            if len(dois) == 1:
                return []  # a DOI OpenAlex cannot parse
            mid = len(dois) // 2
            return fetch(dois[:mid]) + fetch(dois[mid:])

    with open(out_path, "a", encoding="utf-8") as out, open(q_path, "a") as qf:
        for i in range(0, len(todo), batch):
            chunk = todo[i:i + batch]
            for w in fetch(chunk):
                doi = (w.get("doi") or "").lower().replace("https://doi.org/", "")
                out.write(json.dumps(dict(
                    doi=doi,
                    abstract=abstract_from_inverted(w.get("abstract_inverted_index")),
                    keywords=", ".join(k.get("display_name", "") for k in (w.get("keywords") or [])),
                    pdfs=pdf_candidates(w),
                ), ensure_ascii=False) + "\n")
            out.flush()
            qf.write("\n".join(chunk) + "\n")
            qf.flush()
            if (i // batch) % 20 == 0:
                print(f"  openalex {min(i + batch, len(todo)):,}/{len(todo):,}")


# ---------------------------------------------------------------------------
# stage: build
# ---------------------------------------------------------------------------
def looks_like_pdf(url: str) -> bool:
    try:
        with requests.get(url, stream=True, timeout=25, headers={"User-Agent": UA}) as r:
            return r.status_code == 200 and next(r.iter_content(8), b"").startswith(b"%PDF")
    except requests.RequestException:
        return False


def stage_build(wd: Path, verify_workers: int):
    cands = list(read_jsonl(wd / "dblp_candidates.jsonl"))
    if not cands:
        raise SystemExit("no dblp_candidates.jsonl; run the dblp stage first")
    aliases = json.loads((wd / "dblp_aliases.json").read_text())
    oa = {r["doi"]: r for r in read_jsonl(wd / "openalex.jsonl")}
    arx = {r["arxiv_id"]: r for r in read_jsonl(wd / "arxiv_cs_ar.jsonl")}

    # 1) merge venue papers with their arXiv twin; dedupe by normalised title
    venue = sorted((c for c in cands if c["kind"] != "preprint"), key=lambda c: c["year"])
    by_title: dict[str, dict] = {}
    unique: list[dict] = []
    for c in venue:
        nt = norm_title(c["title"])
        if len(nt) >= 20 and nt in by_title:
            continue
        by_title[nt] = c
        unique.append(c)
    for c in (c for c in cands if c["kind"] == "preprint"):
        twin = by_title.get(norm_title(c["title"]))
        if twin is not None and len(norm_title(c["title"])) >= 20:
            twin["arxiv_id"] = twin["arxiv_id"] or c["arxiv_id"]
        else:
            unique.append(c)

    # 2) attach abstract / keywords / pdf candidates
    for c in unique:
        o = oa.get(c.get("doi") or "", {})
        a = arx.get(c.get("arxiv_id") or "", {})
        c["abstract"] = max([o.get("abstract", ""), a.get("abstract", "")], key=len)
        c["keywords"] = o.get("keywords", "")
        pdfs = list(o.get("pdfs", []))
        if c.get("arxiv_id"):
            pdfs.insert(0, f"https://arxiv.org/pdf/{c['arxiv_id']}")
        c["pdfs"] = list(dict.fromkeys(pdfs))

    # 3) optionally verify that the links really serve PDFs
    if verify_workers > 0:
        print(f"verifying PDF links with {verify_workers} workers...")

        def pick(c):
            return next((u for u in c["pdfs"] if looks_like_pdf(u)), None)

        with ThreadPoolExecutor(verify_workers) as ex:
            for c, url in zip(unique, ex.map(pick, unique)):
                c["pdf_url"] = url
    else:
        for c in unique:
            c["pdf_url"] = c["pdfs"][0] if c["pdfs"] else None

    # 4) write DB, TSV, no_pdf.jsonl
    db_path = wd / "hw-papers.db"
    db_path.unlink(missing_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    label = {"preprint": "arXiv"}
    stats: Counter = Counter()
    stats_pdf: Counter = Counter()
    years: Counter = Counter()
    with open(wd / "papers.tsv", "w", encoding="utf-8") as tsv, \
            open(wd / "no_pdf.jsonl", "w", encoding="utf-8") as nop:
        for c in unique:
            venue_name = label.get(c["kind"]) or c["stream"].split("/")[1].upper()
            stats[venue_name] += 1
            if not c["pdf_url"]:
                nop.write(json.dumps(dict(key=c["key"], title=c["title"], year=c["year"],
                                          venue=venue_name, abstract=c["abstract"],
                                          doi=c.get("doi")), ensure_ascii=False) + "\n")
                continue
            stats_pdf[venue_name] += 1
            years[c["year"]] += 1
            pid = c["key"].replace("/", "__")  # safe as a directory name
            tsv.write(f"{pid}\t{c['pdf_url']}\n")
            conn.execute(
                "INSERT OR IGNORE INTO papers (paper_id,title,abstract,keywords,pdf_url,conference,"
                "venue_year,venue_track) VALUES (?,?,?,?,?,?,?,?)",
                (pid, c["title"], c["abstract"] or None, c["keywords"] or None, c["pdf_url"],
                 venue_name, c["year"], c["kind"]))
            for pos, raw in enumerate(c["authors"]):
                primary = aliases.get(raw, raw)  # DBLP's own disambiguation + alias merging
                aid = f"dblp:{primary}"
                conn.execute("INSERT OR IGNORE INTO authors (author_id,display_name) VALUES (?,?)",
                             (aid, re.sub(r"\s\d{4}$", "", primary)))
                conn.execute("INSERT OR IGNORE INTO paper_authors VALUES (?,?,?)", (pid, aid, pos))
    conn.commit()
    n_auth = conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
    conn.close()

    total, with_pdf = sum(stats.values()), sum(stats_pdf.values())
    print(f"\n{total:,} unique papers; {with_pdf:,} have a PDF link ({with_pdf / max(total, 1):.0%}); "
          f"{n_auth:,} authors")
    print("per venue (with pdf / total):")
    for v, n in stats.most_common():
        print(f"  {v:12s} {stats_pdf[v]:6,} / {n:6,}")
    print("by year (with pdf):", ", ".join(f"{y}:{n}" for y, n in sorted(years.items())[-12:]))
    print(f"\nwrote {db_path}, {wd / 'papers.tsv'}, {wd / 'no_pdf.jsonl'}")


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["download", "arxiv", "dblp", "openalex", "build", "all"])
    ap.add_argument("--workdir", default="hw_corpus")
    ap.add_argument("--openalex-key", default=os.environ.get("OPENALEX_API_KEY"))
    ap.add_argument("--mailto", default=os.environ.get("OPENALEX_MAILTO"))
    ap.add_argument("--min-year", type=int, default=2000)
    ap.add_argument("--min-pages", type=int, default=4,
                    help="drop venue papers with a known page count below this (posters, abstracts)")
    ap.add_argument("--include-circuits", action="store_true",
                    help="also ISCAS, ISSCC, VLSI Circuits, JSSC, TCAS (broad analog/circuits content)")
    ap.add_argument("--include-hpc", action="store_true",
                    help="also SC, TPDS, JPDC, PPoPP, HPDC, ... (mostly HPC software)")
    ap.add_argument("--no-arxiv", action="store_true", help="skip the arXiv cs.AR preprint source")
    ap.add_argument("--arxiv-metadata", metavar="FILE",
                    help="use Kaggle's arxiv-metadata-oai-snapshot.json instead of the arXiv API")
    ap.add_argument("--verify-pdfs", type=int, default=0, metavar="WORKERS",
                    help="check each PDF link really returns a PDF (slow; 0 = off)")
    args = ap.parse_args()

    wd = Path(args.workdir)
    wd.mkdir(parents=True, exist_ok=True)
    streams = default_streams(args.include_circuits, args.include_hpc)
    stages = ["download", "arxiv", "dblp", "openalex", "build"] if args.stage == "all" else [args.stage]
    for st in stages:
        print(f"\n=== {st} ===")
        if st == "download":
            stage_download(wd)
        elif st == "arxiv":
            if args.no_arxiv:
                print("skipped (--no-arxiv)")
            else:
                try:
                    stage_arxiv(wd, metadata_path=args.arxiv_metadata)
                except ArxivUnavailable as e:
                    if args.stage != "all":
                        raise SystemExit(str(e))
                    print(f"WARNING: {e}\nContinuing WITHOUT arXiv-only papers. Re-run "
                          "`python build_hw_corpus.py arxiv` later (or use --arxiv-metadata) and "
                          "then re-run the dblp and build stages to add them.")
        elif st == "dblp":
            stage_dblp(wd, streams, args.min_year, args.min_pages)
        elif st == "openalex":
            stage_openalex(wd, args.openalex_key, args.mailto)
        elif st == "build":
            stage_build(wd, args.verify_pdfs)


if __name__ == "__main__":
    sys.exit(main())