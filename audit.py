
import sqlite3

db_path = "hw_corpus/hw-papers.db"
c = sqlite3.connect(db_path)

queries = {
    "Papers without abstracts":
        "SELECT COUNT(*) FROM papers WHERE abstract IS NULL OR TRIM(abstract)=''",

    "Papers without keywords":
        "SELECT COUNT(*) FROM papers WHERE keywords IS NULL OR TRIM(keywords)=''",

    "Unique publication years":
        "SELECT COUNT(DISTINCT venue_year) FROM papers",

    "Papers with no author":
        """SELECT COUNT(*) FROM papers p
           WHERE NOT EXISTS (
               SELECT 1 FROM paper_authors pa
               WHERE pa.paper_id=p.paper_id
           )"""
}

print("\n========== CORPUS AUDIT ==========\n")

for name, query in queries.items():
    result = c.execute(query).fetchone()[0]
    print(f"{name}: {result:,}")

print("\n========== PUBLICATION DISTRIBUTION ==========\n")

for year, count in c.execute(
    """SELECT venue_year, COUNT(*)
       FROM papers
       GROUP BY venue_year
       ORDER BY venue_year"""
):
    print(f"{year}: {count:,}")

print("\n========== AUTHOR STATISTICS ==========\n")

stats = c.execute("""
    SELECT
        COUNT(*),
        SUM(CASE WHEN n=1 THEN 1 ELSE 0 END),
        SUM(CASE WHEN n>=2 THEN 1 ELSE 0 END),
        MAX(n)
    FROM (
        SELECT author_id, COUNT(*) AS n
        FROM paper_authors
        GROUP BY author_id
    )
""").fetchone()

print(f"Total authors: {stats[0]:,}")
print(f"Authors with 1 paper: {stats[1]:,}")
print(f"Authors with 2+ papers: {stats[2]:,}")
print(f"Maximum papers by one author: {stats[3]:,}")

c.close()
print("\n========== AUDIT COMPLETE ==========")
