
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

API_KEY = os.environ.get("COMTRADE_API_KEY")
YEAR = int(os.environ.get("EXTRACTION_YEAR", "2023"))

if not API_KEY:
    raise RuntimeError("COMTRADE_API_KEY is missing")

if not 2012 <= YEAR <= 2025:
    raise ValueError("Year must be between 2012 and 2025")

BASE_URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
OUT = Path("research_data") / str(YEAR)
OUT.mkdir(parents=True, exist_ok=True)

AUDIT = Path("semiconductor_mapping_audit.csv")
REVIEW = Path("semiconductor_hs_concordance_review.csv")

def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

audit = load_csv(AUDIT)
review = {
    r["hs2017_code"]: r
    for r in load_csv(REVIEW)
}

if len(audit) != 59:
    raise ValueError("Expected 59 OECD reference codes")

revision = (
    "H4" if YEAR <= 2017
    else "H5" if YEAR <= 2021
    else "H6"
)

# A source HS code can link to multiple OECD codes.
# Preserve every relationship instead of assigning it
# arbitrarily to one category.
candidates = defaultdict(list)

def add(code, oecd, category, status, source):
    code = str(code).strip()
    if not re.fullmatch(r"\d{6}", code):
        return

    item = {
        "oecd_hs2017": oecd,
        "oecd_category": category,
        "mapping_status": status,
        "mapping_source": source,
    }

    if item not in candidates[code]:
        candidates[code].append(item)

for row in audit:
    oecd = row["hs2017_code"]
    category = row["oecd_category"]
    r = review[oecd]

    if revision == "H5":
        add(oecd, oecd, category,
            "reference_h5", "OECD")

    elif revision == "H4":
        primary = row["h4_candidate"]
        if primary:
            add(primary, oecd, category,
                row["h4_review"], "audit_primary")

        for code in r["h4_codes"].split(";"):
            if code and code != primary:
                add(code, oecd, category,
                    "review_only", "UN_correspondence")

    else:
        primary = row["h6_identity_candidate"]
        if primary:
            add(primary, oecd, category,
                row["h6_review"], "audit_primary")

        for code in r["h6_codes"].split(";"):
            if code and code != primary:
                add(code, oecd, category,
                    "review_only", "UN_correspondence")

codes = sorted(candidates)

if not codes:
    raise RuntimeError("No candidate codes found")

print(f"Year: {YEAR}", flush=True)
print(f"Revision: {revision}", flush=True)
print(f"Unique candidate codes: {len(codes)}", flush=True)

# Preserve the full candidate mapping for review.
(OUT / "candidate_mapping.json").write_text(
    json.dumps(candidates, indent=2),
    encoding="utf-8"
)

# Small batches reduce the risk of truncation.
BATCH_SIZE = 8
MAX_RECORDS = 100000

batches = [
    codes[i:i + BATCH_SIZE]
    for i in range(0, len(codes), BATCH_SIZE)
]

manifest = []
failures = 0

for flow in ("M", "X"):
    for batch_number, batch in enumerate(batches, 1):

        filename = (
            f"SGP_{YEAR}_{flow}_"
            f"batch_{batch_number:03d}.json"
        )
        destination = OUT / filename

        params = {
            "period": str(YEAR),
            "reporterCode": "702",
            "cmdCode": ",".join(batch),
            "flowCode": flow,
            "maxRecords": MAX_RECORDS,
        }

        entry = {
            "year": YEAR,
            "revision_expected": revision,
            "flow": flow,
            "batch": batch_number,
            "requested_codes": batch,
            "retrieved_at": datetime.now(
                timezone.utc
            ).isoformat(),
        }

        print(
            f"Downloading {flow}, batch {batch_number}/"
            f"{len(batches)}",
            flush=True
        )

        try:
            response = requests.get(
                BASE_URL,
                params=params,
                headers={
                    "Ocp-Apim-Subscription-Key": API_KEY
                },
                timeout=120
            )

            if response.status_code != 200:
                raise RuntimeError(
                    f"HTTP {response.status_code}: "
                    f"{response.text[:250]}"
                )

            payload = response.json()

            if payload.get("error"):
                raise ValueError(str(payload["error"]))

            records = payload.get("data")

            if not isinstance(records, list):
                raise ValueError("Invalid API data structure")

            if len(records) >= MAX_RECORDS:
                raise ValueError("Possible truncated response")

            # Check basic requested dimensions.
            for record in records:
                if str(record.get("period")) != str(YEAR):
                    raise ValueError("Unexpected year")
                if str(record.get("reporterCode")) != "702":
                    raise ValueError("Unexpected reporter")
                if str(record.get("flowCode")) != flow:
                    raise ValueError("Unexpected trade flow")
                if str(record.get("cmdCode")) not in batch:
                    raise ValueError("Unexpected product code")

            # Store original Comtrade observations,
            # not harmonised or aggregated values.
            destination.write_text(
                json.dumps(records, ensure_ascii=False),
                encoding="utf-8"
            )

            entry["status"] = (
                "downloaded" if records else "empty_review"
            )
            entry["record_count"] = len(records)
            entry["file"] = filename

            print(
                f"Saved {len(records)} records",
                flush=True
            )

        except Exception as exc:
            failures += 1
            entry["status"] = "failed"
            entry["error"] = str(exc)
            print(f"ERROR: {exc}", flush=True)

        manifest.append(entry)

        # Save progress after every batch.
        (OUT / "manifest.json").write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8"
        )

        time.sleep(1.5)

print(f"Completed {YEAR}; failed batches: {failures}")

if failures:
    sys.exit(1)
