
import csv
from pathlib import Path
import requests

URL = "https://comtradeapi.un.org/public/v1/getDA/C/A/HS"

response = requests.get(
    URL,
    params={"reporterCode": "702"},
    timeout=120
)
response.raise_for_status()

payload = response.json()
records = payload.get("data", [])

rows = []

for record in records:
    if str(record.get("reporterCode")) != "702":
        continue

    year = int(record.get("period", 0))

    if 2012 <= year <= 2025:
        rows.append({
            "year": year,
            "classification": record.get(
                "classificationCode", ""
            ),
            "original": record.get(
                "isOriginalClassification", ""
            ),
            "total_records": record.get(
                "totalRecords", ""
            ),
        })

rows.sort(key=lambda x: (
    x["year"],
    x["classification"]
))

Path("research_data").mkdir(exist_ok=True)

output = "research_data/hs_availability.csv"

with open(output, "w", newline="") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "year",
            "classification",
            "original",
            "total_records"
        ]
    )
    writer.writeheader()
    writer.writerows(rows)

for row in rows:
    print(row)

print(f"Saved {len(rows)} records to {output}")

if not rows:
    raise RuntimeError(
        "No Singapore availability records found"
    )
