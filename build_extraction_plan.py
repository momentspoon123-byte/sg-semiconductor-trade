
import csv
from pathlib import Path

SOURCE = Path("semiconductor_hs_concordance_review.csv")
OUTPUT = Path("research_data/extraction_plan.csv")

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

with SOURCE.open(encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

plan = []

for year in range(2012, 2026):
    if year <= 2017:
        revision = "H4"
        code_field = "h4_codes"
        status_field = "h4_status"
    elif year <= 2021:
        revision = "H5"
        code_field = "hs2017_code"
        status_field = None
    else:
        revision = "H6"
        code_field = "h6_codes"
        status_field = "h6_status"

    for row in rows:
        status = (
            row.get(status_field, "")
            if status_field else "reference"
        )

        raw_codes = row.get(code_field, "")

        # Do not automatically expand ambiguous mappings.
        if status not in ("one_to_one", "reference"):
            continue

        codes = [
            c.strip()
            for c in raw_codes.replace(";", ",").split(",")
            if c.strip()
        ]

        for code in codes:
            if not (len(code) == 6 and code.isdigit()):
                continue

            for flow in ("M", "X"):
                plan.append({
                    "year": year,
                    "hs_revision": revision,
                    "hs_code": code,
                    "oecd_hs2017": row["hs2017_code"],
                    "oecd_category": row["oecd_category"],
                    "flow": flow,
                    "mapping_status": status,
                })

with OUTPUT.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "year",
            "hs_revision",
            "hs_code",
            "oecd_hs2017",
            "oecd_category",
            "flow",
            "mapping_status",
        ],
    )
    writer.writeheader()
    writer.writerows(plan)

print(f"Created {len(plan)} planned extraction requests")
print(f"Saved to {OUTPUT}")
