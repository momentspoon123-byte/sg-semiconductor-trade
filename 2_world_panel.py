"""Step 2. Cut CEPII's BACI and Gravity files down to what we need.

BACI: every country's trade in our 15 products, 2012-2024, HS 2012 codes.
Gravity: distance, border, language and trade agreements per country pair.
"""
import io
import sys
import zipfile

import numpy as np
import pandas as pd

from common import BASKET_OF, SOURCE, TAIWAN, WORK, add_summary


def member(z, *needles):
    hits = [n for n in z.namelist() if n.lower().endswith(".csv")
            and all(s.lower() in n.lower() for s in needles)]
    if not hits:
        sys.exit(f"No CSV matching {needles} in the zip: {z.namelist()[:20]}")
    return sorted(hits)


def fix_text(s):
    """Repair accents that were garbled in the source file."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def load_baci(path):
    codes, parts = {int(c) for c in BASKET_OF}, []
    with zipfile.ZipFile(path) as z:
        cc = pd.read_csv(z.open(member(z, "country_codes")[0]),
                         keep_default_na=False)
        cc.columns = [c.strip().lower() for c in cc.columns]
        num = next(c for c in cc if c == "country_code" or c == "i")
        iso = next(c for c in cc if "iso3" in c or "iso_3" in c)
        name = next(c for c in cc if "name" in c)
        for n in member(z, "baci_hs12_y"):
            for chunk in pd.read_csv(z.open(n), chunksize=2_000_000,
                                     usecols=["t", "i", "j", "k", "v"],
                                     dtype={"k": "int32"}):
                parts.append(chunk[chunk.k.isin(codes)])
            print("read", n, flush=True)
    d = pd.concat(parts)
    d["v"] = pd.to_numeric(d.v, errors="coerce")
    d["basket"] = d.k.astype(str).map(BASKET_OF)
    d["usd"] = d.v * 1000                      # BACI is in US$ thousands
    d = d.groupby(["t", "basket", "i", "j"], as_index=False).usd.sum()
    cc = cc[[num, iso, name]].set_axis(["code", "iso3", "name"], axis=1)
    cc["code"] = cc.code.astype(int)
    cc["name"] = cc["name"].map(fix_text)
    # BACI records Taiwan as code 490 "Other Asia, nes".
    cc.loc[cc.code == 490, ["iso3", "name"]] = ["TWN", TAIWAN]
    cc.loc[cc.code == 410, "name"] = "South Korea"
    cc.loc[cc.code == 344, "name"] = "Hong Kong"
    cc.loc[cc.code == 842, "name"] = "United States"
    cc = cc.drop_duplicates("code").set_index("code")
    missing = set(d.i) | set(d.j)
    missing -= set(cc.index)
    if missing:
        sys.exit(f"BACI country codes without a name: {missing}")
    for s, c in (("o", "i"), ("d", "j")):
        d["code_" + s] = d[c]
        d["iso_" + s] = d[c].map(cc.iso3)
        d["name_" + s] = d[c].map(cc.name)
    return d.rename(columns={"t": "year"}).drop(columns=["i", "j"])


def load_gravity(path, years):
    want = ["year", "iso3_o", "iso3_d", "country_exists_o",
            "country_exists_d", "distw_harmonic", "dist", "contig",
            "comlang_off", "fta_wto"]
    parts = []
    with zipfile.ZipFile(path) as z:
        n = max(member(z, "gravity_v"), key=lambda x: z.getinfo(x).file_size)
        for chunk in pd.read_csv(z.open(n), usecols=want,
                                 chunksize=1_000_000):
            parts.append(chunk[chunk.year >= min(years) - 1])
    g = pd.concat(parts)
    g["dist"] = g.distw_harmonic.fillna(g.dist)
    # A code can appear twice (e.g. a country before and after a split):
    # keep the version that exists in that year.
    g["exists"] = g.country_exists_o + g.country_exists_d
    g = g[g.dist > 0].sort_values("exists", ascending=False)
    g = g.drop_duplicates(["year", "iso3_o", "iso3_d"])
    last = int(g.year.max())
    g = g[["year", "iso3_o", "iso3_d", "dist", "contig", "comlang_off",
           "fta_wto"]].rename(columns={"iso3_o": "iso_o", "iso3_d": "iso_d",
                                       "fta_wto": "rta"})
    # The file stops before BACI does: carry the final year forward.
    extra = [g[g.year == last].assign(year=y) for y in years if y > last]
    return pd.concat([g, *extra]), last


def build_panel(trade, grav):
    """Every possible country pair, with distances and other links."""
    out = []
    known = set(grav.iso_o) & set(grav.iso_d)
    for (y, b), t in trade.groupby(["year", "basket"]):
        t = t[t.iso_o.isin(known) & t.iso_d.isin(known)]
        # Keep every possible pair, so that "no trade" counts as a zero.
        full = pd.MultiIndex.from_product(
            [t.iso_o.unique(), t.iso_d.unique()],
            names=["iso_o", "iso_d"]).to_frame(index=False)
        full = full[full.iso_o != full.iso_d]
        full = full.merge(t[["iso_o", "iso_d", "usd"]], how="left")
        out.append(full.assign(year=y, basket=b, usd=full.usd.fillna(0)))
    p = pd.concat(out).merge(grav, on=["year", "iso_o", "iso_d"], how="left")
    p = p.dropna(subset=["dist"])
    for c in ("contig", "comlang_off", "rta"):
        p[c] = p[c].fillna(0)
    p["ln_dist"] = np.log(p.dist)
    return p


def main():
    WORK.mkdir(exist_ok=True)
    trade = load_baci(next(SOURCE.glob("BACI_HS12*.zip")))
    years = sorted(trade.year.unique())
    grav, last = load_gravity(next(SOURCE.glob("Gravity*.zip")), years)
    trade.to_pickle(WORK / "trade.pkl")

    grav.to_pickle(WORK / "gravity.pkl")
    p = build_panel(trade, grav)
    p.to_pickle(WORK / "panel.pkl")

    kept = p.usd.sum() / trade.usd.sum()
    if kept < 0.95:
        sys.exit(f"Only {kept:.1%} of trade value matched the gravity file")
    if not (trade.iso_o == "TWN").any() or not (p.iso_o == "TWN").any():
        sys.exit("Taiwan did not match - check country codes")
    (WORK / "gravity_last_year.txt").write_text(str(last))
    add_summary("## 2. World panel (CEPII BACI + Gravity)\n")
    add_summary(f"Years {years[0]}-{years[-1]}; {len(p):,} country-pair rows; "
                f"{(p.usd == 0).mean():.0%} are zeros; {kept:.1%} of trade "
                f"value matched to distances. Gravity variables end in {last} "
                "and are held constant after that.\n")
    s = trade[(trade.iso_o == "SGP") | (trade.iso_d == "SGP")]
    add_summary("BACI core totals for Singapore, US$bn (expect differences "
                "from Comtrade: BACI reconciles both sides' reports)\n\n"
                "| Year | Exports | Imports |\n|---|---|---|")
    for y in years:
        q = s[(s.year == y) & (s.basket == "core")]
        add_summary(f"| {y} | {q[q.iso_o == 'SGP'].usd.sum()/1e9:.1f} | "
                    f"{q[q.iso_d == 'SGP'].usd.sum()/1e9:.1f} |")


if __name__ == "__main__":
    main()
