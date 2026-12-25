
import csv
from collections import Counter
from pathlib import Path

FILE = Path("semiconductor_hs_concordance_review.csv")

with FILE.open(newline="", encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    rows = list(reader)

print("Columns found:")
print(reader.fieldnames)

print("\nTotal OECD reference rows:", len(rows))

if len(rows) != 59:
    raise ValueError(
        f"Expected 59 OECD codes, found {len(rows)}"
    )

print("\nMapping values by column:")

for column in reader.fieldnames:
    if any(word in column.lower() for word in
           ["quality", "status", "review"]):

        counts = Counter(
            str(row.get(column, "")).strip()
            for row in rows
        )

        print(f"\n{column}:")
        for value, count in counts.items():
            print(f"  {value or '(blank)'}: {count}")

print("\nMapping review completed.")

