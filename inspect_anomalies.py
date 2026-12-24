
import sqlite3

c = sqlite3.connect("hw_corpus/hw-papers.db")
c.row_factory = sqlite3.Row

print("\n===== 2027 PAPERS =====")
rows = c.execute("""
    SELECT paper_id, title, conference, venue_year, pdf_url
    FROM papers
    WHERE venue_year > 2026
    ORDER BY venue_year, title
""").fetchall()

for r in rows:
    print(dict(r))

print("\n===== PAPERS WITHOUT ABSTRACTS =====")
rows = c.execute("""
    SELECT paper_id, title, conference, venue_year, pdf_url
    FROM papers
    WHERE abstract IS NULL OR TRIM(abstract) = ''
    LIMIT 30
""").fetchall()

for r in rows:
    print(dict(r))

print("\n===== ABSTRACTS BY YEAR =====")
for year, total, missing in c.execute("""
    SELECT venue_year,
           COUNT(*),
           SUM(CASE WHEN abstract IS NULL OR TRIM(abstract) = ''
                    THEN 1 ELSE 0 END)
    FROM papers
    GROUP BY venue_year
    ORDER BY venue_year
"""):
    print(f"{year}: {missing}/{total} missing abstracts")

c.close()
