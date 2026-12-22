
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
OUTPUT = Path("data/trade_partners.json")

PARAMS = {
    "period": "2023",
    "reporterCode": "702",
    "cmdCode": "854231",
    "flowCode": "X",
    "maxRecords": 500
}


def main():
    print("Connecting to UN Comtrade...")

    response = requests.get(
        URL,
        params=PARAMS,
        timeout=60
    )

    response.raise_for_status()
    payload = response.json()

    records = payload.get("data", [])

    if not records:
        raise ValueError(
            "No records returned. Existing data preserved."
        )

    processed = []

    for record in records:
        if record.get("partnerCode") in (None, 0):
            continue

        if record.get("customsCode") != "C00":
            continue

        if record.get("motCode") != 0:
            continue

        if record.get("cmdCode") != "854231":
            continue

        if record.get("flowCode") != "X":
            continue

        value = record.get("primaryValue")

        if value is None:
            continue

        processed.append({
            "year": int(record["period"]),
            "partner_code": int(record["partnerCode"]),
            "hs_code": str(record["cmdCode"]),
            "trade_value_usd": float(value)
        })

    processed.sort(
        key=lambda x: x["trade_value_usd"],
        reverse=True
    )

    processed = processed[:15]

    if len(processed) < 15:
        raise ValueError(
            "Fewer than 15 partners returned. "
            "Existing data preserved."
        )

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary = OUTPUT.with_suffix(".tmp")

    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(processed, f, indent=2)

    temporary.replace(OUTPUT)

    print("Successfully updated:", OUTPUT)
    print("Records:", len(processed))
    print(
        "Updated at:",
        datetime.now(timezone.utc).isoformat()
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Update failed:", error)
        sys.exit(1)

