"""Step 1. Rebuild the trade tab's data from UN Comtrade, at HS-code level.

Fixes the missing partners (Taiwan, France, Switzerland, Norway) and checks
that partners add up to Comtrade's own world total for every year, flow and
product. Stops with an error if they do not.
"""
import json
import os
import sys
import time

import requests

from common import BASKET_OF, COMTRADE_NAMES, DATA, add_summary

URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
YEARS = range(2012, 2026)
OUT = DATA / "dashboard_trade_data.json"
KEY = os.environ.get("COMTRADE_API_KEY")
if not KEY:
    sys.exit("COMTRADE_API_KEY is missing. Check Settings > Secrets and "
             "variables > Actions in your repository.")


def fetch(year):
    params = {"period": year, "reporterCode": 702, "flowCode": "M,X",
              "cmdCode": ",".join(BASKET_OF), "customsCode": "C00",
              "motCode": 0, "partner2Code": 0, "maxRecords": 100000}
    error = None
    for attempt in range(5):
        try:
            r = requests.get(URL, params=params, timeout=180,
                             headers={"Ocp-Apim-Subscription-Key": KEY})
            if r.status_code == 200:
                payload = r.json()
                if payload.get("error"):
                    raise ValueError(payload["error"])
                rows = payload.get("data") or []
                if len(rows) >= 100000:
                    raise ValueError("response may be truncated")
                return rows
            error = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (401, 403):
                break
        except (requests.RequestException, ValueError) as exc:
            error = str(exc)
        time.sleep(10 * (attempt + 1))
    sys.exit(f"Comtrade request for {year} failed: {error}")


def main():
    old = json.loads(OUT.read_text(encoding="utf-8"))
    names, before = {}, {}
    if "records" in old:                       # original basket-level format
        for r in old["records"]:
            names[int(r["partner_code"])] = r["partner"]
            k = (r["year"], r["flow"], r["basket"], int(r["partner_code"]))
            before[k] = before.get(k, 0) + r["usd"]
    else:                                      # this script has run before
        names = {int(k): v for k, v in old["partners"].items()}
    names.update(COMTRADE_NAMES)

    cells, world, revision, unknown = {}, {}, {}, set()
    for year in YEARS:
        rows = fetch(year)
        if not rows:
            sys.exit(f"Comtrade returned nothing for {year}")
        for r in rows:
            if (str(r.get("customsCode")) != "C00" or
                    int(r.get("motCode") or 0) or
                    int(r.get("partner2Code") or 0)):
                continue
            hs, flow = str(r["cmdCode"]), r["flowCode"]
            if hs not in BASKET_OF or flow not in ("M", "X"):
                continue
            usd = float(r.get("primaryValue") or 0)
            partner = int(r["partnerCode"])
            revision[year] = r.get("classificationCode")
            target = world if partner == 0 else cells
            key = (year, flow, hs) if partner == 0 else (year, flow, hs, partner)
            if key in target:
                sys.exit(f"Duplicate Comtrade record: {key}")
            target[key] = usd
            if partner and partner not in names:
                unknown.add(partner)
                names[partner] = f"Unspecified area (code {partner})"
        print(f"{year}: {len(rows)} records", flush=True)
        time.sleep(2)

    # Check 1: partners must add up to the published world total.
    sums = {}
    for (y, f, hs, _), v in cells.items():
        sums[y, f, hs] = sums.get((y, f, hs), 0) + v
    bad = [(k, round(sums.get(k, 0)), round(world.get(k, 0)))
           for k in set(sums) | set(world)
           if abs(sums.get(k, 0) - world.get(k, 0)) >
           max(1000, 0.001 * world.get(k, 0))]
    if bad:
        sys.exit(f"Partners do not add up to the world total: {bad[:10]}")

    # Check 2: partners that were already on the site should be unchanged.
    new = {}
    for (y, f, hs, p), v in cells.items():
        k = (y, f, BASKET_OF[hs], p)
        new[k] = new.get(k, 0) + v
    changed = [k for k, v in before.items()
               if abs(new.get(k, 0) - v) > max(1000, 0.001 * v)]

    records = [[y, f, hs, p, round(v)]
               for (y, f, hs, p), v in sorted(cells.items()) if v > 0]
    used = {r[3] for r in records}
    OUT.write_text(json.dumps({
        "metadata": {
            "source": "UN Comtrade, Singapore as reporter, nominal US$",
            "status": "PROVISIONAL",
            "fields": ["year", "flow", "hs", "partner_code", "usd"]},
        "partners": {str(p): names[p] for p in sorted(used)},
        "revisions": {str(y): revision[y] for y in revision},
        "rows": records}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")

    add_summary("## 1. Singapore trade (UN Comtrade)\n")
    add_summary("Partners add up to the world total for every year, flow and "
                "product.\n")
    add_summary("| Year | Flow | Basket | Total US$bn | Taiwan US$bn | "
                "Previously on site US$bn |\n|---|---|---|---|---|---|")
    for y in YEARS:
        for f in "MX":
            for b in ("core", "specialised_equipment"):
                t = sum(v for k, v in new.items() if k[:3] == (y, f, b))
                o = sum(v for k, v in before.items() if k[:3] == (y, f, b))
                add_summary(f"| {y} | {f} | {b} | {t/1e9:.2f} | "
                            f"{new.get((y, f, b, 490), 0)/1e9:.2f} | "
                            f"{o/1e9:.2f} |")
    add_summary(f"\nExisting partner values that changed: {len(changed)} of "
                f"{len(before)}. Unnamed partner codes: {sorted(unknown)}\n")


if __name__ == "__main__":
    main()
