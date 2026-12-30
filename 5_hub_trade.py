"""Step 5. Hub view: what each country itself reports exporting.

BACI blends exporters' and importers' reports, which loses many goods that
only pass through Singapore. Here every flow follows one rule instead: the
exporter's own report of where the goods were sent, re-exports included.

A country that did not report in a year is filled in from BACI.
"""
import importlib
import json
import os
import sys
import time

import pandas as pd
import requests

from common import BASKET_OF, BASKETS, DATA, WORK, add_summary

URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
KEY = os.environ.get("COMTRADE_API_KEY")
LIMIT = 100000
CODES = list(BASKET_OF)


def fetch(year, codes, **query):
    """One request; if the answer hits the size limit, split and retry."""
    params = {"period": year, "cmdCode": ",".join(codes), "customsCode": "C00",
              "motCode": 0, "partner2Code": 0, "maxRecords": LIMIT, **query}
    error = None
    for attempt in range(5):
        try:
            r = requests.get(URL, params=params, timeout=300,
                             headers={"Ocp-Apim-Subscription-Key": KEY})
            if r.status_code == 200:
                payload = r.json()
                if payload.get("error"):
                    raise ValueError(payload["error"])
                rows = payload.get("data") or []
                time.sleep(2)
                if len(rows) < LIMIT:
                    return rows
                if len(codes) == 1:
                    sys.exit(f"{year} {codes}: too many records")
                half = len(codes) // 2
                return (fetch(year, codes[:half], **query)
                        + fetch(year, codes[half:], **query))
            error = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (401, 403):
                break
        except (requests.RequestException, ValueError) as exc:
            error = str(exc)
        time.sleep(15 * (attempt + 1))
    sys.exit(f"Comtrade request for {year} failed: {error}")


def table(rows):
    """Comtrade records -> year, basket, reporter, partner, usd."""
    d = pd.DataFrame([
        (int(r["period"]), BASKET_OF[str(r["cmdCode"])], str(r["cmdCode"]),
         int(r["reporterCode"]), int(r["partnerCode"]),
         float(r.get("primaryValue") or 0))
        for r in rows
        if str(r["cmdCode"]) in BASKET_OF and int(r["partnerCode"])
        and str(r.get("customsCode")) == "C00"
        and not int(r.get("motCode") or 0)
        and not int(r.get("partner2Code") or 0)],
        columns=["year", "basket", "hs", "reporter", "partner", "usd"])
    if d.duplicated(["year", "hs", "reporter", "partner"]).any():
        sys.exit("Comtrade returned duplicate records")
    return d.groupby(["year", "basket", "reporter", "partner"],
                     as_index=False).usd.sum()


def singapore():
    """Singapore's own reports, as already checked in step 1."""
    d = json.loads((DATA / "dashboard_trade_data.json").read_text("utf-8"))
    s = pd.DataFrame(d["rows"], columns=["year", "flow", "hs", "partner",
                                         "usd"])
    s["basket"] = s.hs.astype(str).map(BASKET_OF)
    return s.groupby(["year", "flow", "basket", "partner"],
                     as_index=False).usd.sum()


def two_sides(sg, theirs_x, theirs_m):
    """Singapore's figure next to the partner's figure for the same trade."""
    out = {}
    for flow, theirs in (("M", theirs_x), ("X", theirs_m)):
        other = theirs.set_index(["year", "basket", "reporter"]).usd
        for (y, b), q in sg[sg.flow == flow].groupby(["year", "basket"]):
            out[f"{b}|{flow}|{y}"] = [
                [int(r.partner), round(r.usd),
                 round(other[y, b, r.partner])
                 if (y, b, r.partner) in other.index else None]
                for r in q.nlargest(25, "usd").itertuples()]
    return out


def main():
    if not KEY:
        sys.exit("COMTRADE_API_KEY is missing")
    baci = pd.read_pickle(WORK / "trade.pkl")
    info = pd.concat([
        baci[["code_o", "iso_o", "name_o"]].set_axis(["c", "iso", "name"],
                                                     axis=1),
        baci[["code_d", "iso_d", "name_d"]].set_axis(["c", "iso", "name"],
                                                     axis=1)
    ]).drop_duplicates("c").set_index("c")
    years = sorted(int(y) for y in baci.year.unique())

    # Every country's exports. Five products per request keeps answers small.
    raw = []
    for y in years:
        rows = []
        for i in range(0, len(CODES), 5):
            rows += fetch(y, CODES[i:i + 5], flowCode="X")
        raw.append(table(rows))
        print(f"{y}: {len(rows)} records, "
              f"{raw[-1].reporter.nunique()} countries", flush=True)
    x = pd.concat(raw)

    # Unknown codes are groups or "not specified" areas: no location to use.
    ok = x.reporter.isin(info.index) & x.partner.isin(info.index)
    unknown = 1 - x[ok].usd.sum() / x.usd.sum()
    x = x[ok & (x.reporter != x.partner) & (x.usd > 0)]

    # Check: Singapore's rows must match the Trade tab.
    sg = singapore()
    a = x[x.reporter == 702].groupby(["year", "basket"]).usd.sum()
    b = sg[(sg.flow == "X") & sg.partner.isin(info.index)
           & sg.year.isin(years)].groupby(["year", "basket"]).usd.sum()
    gap = (a / b - 1).abs()
    if len(a) != len(b) or gap.isna().any() or gap.max() > 0.01:
        sys.exit(f"Singapore does not match the Trade tab: {gap.max():.1%}")

    # Fill countries that sent no report that year from BACI.
    reported = set(zip(x.year, x.reporter))
    fill = baci[[k not in reported for k in zip(baci.year, baci.code_o)]]
    x = x.rename(columns={"reporter": "code_o", "partner": "code_d"})
    for s in "od":
        x["iso_" + s] = x["code_" + s].map(info.iso)
        x["name_" + s] = x["code_" + s].map(info["name"])
    hub = pd.concat([x, fill[x.columns]], ignore_index=True)
    share = fill.usd.sum() / hub.usd.sum()
    if share > 0.25:
        sys.exit(f"{share:.0%} of trade would come from BACI: too much")
    hub.to_pickle(WORK / "trade_hub.pkl")

    panel = importlib.import_module("2_world_panel").build_panel(
        hub, pd.read_pickle(WORK / "gravity.pkl"))
    panel.to_pickle(WORK / "panel_hub.pkl")

    # Both sides of Singapore's trade, for the comparison on the Trade tab.
    theirs_x, theirs_m = [], []
    for y in sorted(sg.year.unique()):
        theirs_x.append(table(fetch(int(y), CODES, flowCode="X",
                                    partnerCode=702)))
        theirs_m.append(table(fetch(int(y), CODES, flowCode="M",
                                    partnerCode=702)))
    (DATA / "two_sides.json").write_text(json.dumps(
        two_sides(sg, pd.concat(theirs_x), pd.concat(theirs_m)),
        separators=(",", ":")), encoding="utf-8")

    big = fill.groupby(["year", "name_o"]).usd.sum()
    big = big[big > 1e9].sort_values(ascending=False)
    add_summary("## 5. Hub view (each exporter's own Comtrade reports)\n\n"
                f"Filled in from BACI: {share:.1%} of trade value. Left out "
                f"because the area is not specified: {unknown:.1%}.\n")
    if len(big):
        add_summary("Largest gaps filled: " + "; ".join(
            f"{n} {y} (${v/1e9:.1f}bn)" for (y, n), v in big[:25].items()))
    tw = {y for y, c in reported if c == 490}
    add_summary("Taiwan's own reports found for: "
                f"{', '.join(map(str, sorted(tw))) or 'no years'}\n")


if __name__ == "__main__":
    main()
