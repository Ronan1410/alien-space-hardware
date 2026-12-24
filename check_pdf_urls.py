
import sqlite3
import requests

DB = "hw_corpus/hw-papers.db"

c = sqlite3.connect(DB)

# Check papers with missing abstracts and all future-year records.
rows = c.execute("""
    SELECT paper_id, title, pdf_url
    FROM papers
    WHERE abstract IS NULL
       OR TRIM(abstract) = ''
       OR venue_year > 2026
""").fetchall()

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; HardwareCorpusAudit/1.0)"
})

print(f"Checking {len(rows)} URLs\n")

results = {
    "PDF": 0,
    "HTML/non-PDF": 0,
    "Uncertain": 0,
    "Error": 0
}

for paper_id, title, url in rows:
    try:
        r = session.get(
            url,
            headers={"Range": "bytes=0-7"},
            stream=True,
            timeout=20,
            allow_redirects=True
        )

        content = next(r.iter_content(chunk_size=8), b"")
        content_type = r.headers.get("Content-Type", "").lower()
        status = r.status_code

        if content.startswith(b"%PDF-"):
            category = "PDF"
        elif "text/html" in content_type:
            category = "HTML/non-PDF"
        elif status >= 400:
            category = "Error"
        else:
            category = "Uncertain"

        results[category] += 1

        print(
            f"[{category}] HTTP {status} | "
            f"{paper_id} | {title[:65]}"
        )

        r.close()

    except requests.RequestException as e:
        results["Error"] += 1
        print(f"[Error] {paper_id} | {str(e)[:120]}")

print("\n========== RESULTS ==========")
for category, count in results.items():
    print(f"{category}: {count}")

c.close()
