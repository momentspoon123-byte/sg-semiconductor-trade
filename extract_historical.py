
import os
import json
import time
from pathlib import Path

import requests


# ==========================================
# 1. API CONFIGURATION
# ==========================================

API_KEY = os.environ.get("COMTRADE_API_KEY")

if not API_KEY:
    raise RuntimeError(
        "COMTRADE_API_KEY is missing. "
        "Check your GitHub Actions repository secrets."
    )

BASE_URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"

REPORTER_CODE = "702"  # Singapore

# Pilot extraction
YEARS = [2023, 2024]
HS_CODES = ["854231"]
FLOWS = ["M", "X"]

# Output folders
OUTPUT_DIR = Path("research_data/raw")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

MANIFEST_PATH = Path("research_data/manifest.json")

# API authentication
HEADERS = {
    "Ocp-Apim-Subscription-Key": API_KEY
}

manifest = []


# ==========================================
# 2. DOWNLOAD TRADE DATA
# ==========================================

for year in YEARS:

    for hs_code in HS_CODES:

        for flow in FLOWS:

            print(
                f"\nRetrieving {year}, "
                f"HS {hs_code}, Flow {flow}",
                flush=True
            )

            params = {
                "period": str(year),
                "reporterCode": REPORTER_CODE,
                "cmdCode": hs_code,
                "flowCode": flow,
                "maxRecords": 500
            }

            filename = (
                f"SGP_{year}_{hs_code}_{flow}.json"
            )

            output_path = OUTPUT_DIR / filename

            try:

                response = requests.get(
                    BASE_URL,
                    params=params,
                    headers=HEADERS,
                    timeout=120
                )

                # Display useful error information
                if response.status_code != 200:
                    print(
                        "HTTP status:",
                        response.status_code
                    )
                    print(
                        "API response:",
                        response.text[:500]
                    )

                response.raise_for_status()

                payload = response.json()
                records = payload.get("data", [])

                if not isinstance(records, list):
                    raise ValueError(
                        "Unexpected API response format"
                    )

                if not records:
                    raise ValueError(
                        "No records returned"
                    )

                # Save raw records
                output_path.write_text(
                    json.dumps(
                        records,
                        indent=2,
                        ensure_ascii=False
                    ),
                    encoding="utf-8"
                )

                manifest.append({
                    "year": year,
                    "hs_code": hs_code,
                    "flow": flow,
                    "status": "success",
                    "records": len(records),
                    "file": str(output_path)
                })

                print(
                    f"SUCCESS: Saved {len(records)} records "
                    f"to {output_path}",
                    flush=True
                )

            except Exception as error:

                manifest.append({
                    "year": year,
                    "hs_code": hs_code,
                    "flow": flow,
                    "status": "failed",
                    "error": str(error)
                })

                print(
                    f"ERROR: {error}",
                    flush=True
                )

            # Avoid sending requests too quickly
            time.sleep(1.5)


# ==========================================
# 3. SAVE EXTRACTION MANIFEST
# ==========================================

MANIFEST_PATH.write_text(
    json.dumps(
        manifest,
        indent=2,
        ensure_ascii=False
    ),
    encoding="utf-8"
)

successful = sum(
    item["status"] == "success"
    for item in manifest
)

failed = sum(
    item["status"] == "failed"
    for item in manifest
)

print("\n================================")
print("EXTRACTION SUMMARY")
print("================================")
print(f"Successful requests: {successful}")
print(f"Failed requests: {failed}")
print(f"Manifest saved: {MANIFEST_PATH}")

if failed:
    raise SystemExit(
        "Extraction incomplete: one or more requests failed."
    )

print("\nExtraction completed successfully!")
