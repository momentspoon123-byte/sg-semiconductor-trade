
import os
import json
import time
from pathlib import Path

import requests

API_KEY = os.environ.get("COMTRADE_API_KEY")

if not API_KEY:
    raise RuntimeError("COMTRADE_API_KEY is missing")

BASE_URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"

YEARS = [2023, 2024]
HS_CODES = ["854231"]
FLOWS = ["M", "X"]

OUTPUT_DIR = Path("research_data/raw")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

manifest = []

for year in YEARS:
    for hs_code in HS_CODES:
        for flow in FLOWS:

            print(
                f"Retrieving {year}, "
                f"HS {hs_code}, Flow {flow}",
                flush=True
            )

            params = {
                "period": str(year),
                "reporterCode": "702",
                "partnerCode": "all",
                "cmdCode": hs_code,
                "flowCode": flow,
                "maxRecords": 100000
            }

            try:
                response = requests.get(
                    BASE_URL,
                    params=params,
                    headers={
                        "Ocp-Apim-Subscription-Key": API_KEY
                    },
                    timeout=120
                )

                response.raise_for_status()

                payload = response.json()
                records = payload.get("data", [])

                if not isinstance(records, list):
                    raise ValueError("Unexpected API response")

                if not records:
                    raise ValueError("No records returned")

                filename = f"SGP_{year}_{hs_code}_{flow}.json"

                output_path = OUTPUT_DIR / filename

                output_path.write_text(
                    json.dumps(records, indent=2),
                    encoding="utf-8"
                )

                manifest.append({
                    "year": year,
                    "hs_code": hs_code,
                    "flow": flow,
                    "status": "success",
                    "records": len(records)
                })

                print(
                    f"Saved {len(records)} records",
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

                print(f"ERROR: {error}", flush=True)

            time.sleep(1.2)

manifest_path = Path("research_data/manifest.json")

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

failed = sum(
    item["status"] == "failed"
    for item in manifest
)

print(f"Extraction finished. Failed requests: {failed}")

if failed:
    raise SystemExit(1)
