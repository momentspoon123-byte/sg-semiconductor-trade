"""Step 3. Social network analysis of world trade, per year and basket.

Countries are nodes; each export flow is a directed link weighted by US$.
"""
import json
import sys

import networkx as nx
import pandas as pd

from common import BASKETS, DATA, WORK, add_summary

MIN_LINK = 1_000_000       # ignore links under US$1m (reporting noise)
VIEW = "_hub" if "hub" in sys.argv[1:] else ""   # which data to use
NODES_SHOWN, LINKS_SHOWN = 20, 60


def measure(t):
    g = nx.DiGraph()
    for r in t.itertuples():
        # Betweenness needs a length: bigger trade = shorter step.
        g.add_edge(r.iso_o, r.iso_d, usd=r.usd, length=1 / r.usd)
    u = nx.Graph()
    for a, b, d in g.edges(data=True):
        w = u.get_edge_data(a, b, {"usd": 0})["usd"]
        u.add_edge(a, b, usd=w + d["usd"])
    groups = nx.community.louvain_communities(u, weight="usd", seed=42)
    groups = sorted(groups, key=lambda c: -u.subgraph(c).size("usd"))
    m = pd.DataFrame({
        "exports": dict(g.out_degree(weight="usd")),
        "imports": dict(g.in_degree(weight="usd")),
        "partners": {n: len(set(g.pred[n]) | set(g.succ[n])) for n in g},
        "betweenness": nx.betweenness_centrality(g, weight="length"),
        "pagerank": nx.pagerank(g, weight="usd"),
        "group": {n: i for i, c in enumerate(groups) for n in c}})
    m["total"] = m.exports + m.imports
    for c in ("exports", "imports", "total", "partners", "betweenness",
              "pagerank"):
        m["rank_" + c] = m[c].rank(ascending=False, method="min").astype(int)
    return g, m


def main():
    t = pd.read_pickle(WORK / f"trade{VIEW}.pkl")
    names = dict(zip(t.iso_o, t.name_o)) | dict(zip(t.iso_d, t.name_d))
    out = {"years": sorted(int(y) for y in t.year.unique()), "names": {},
           "min_link_usd": MIN_LINK, "slices": {}}
    add_summary(f"## Network {VIEW or '_producer'}\n\nSingapore's rank in the core network\n\n"
                "| Year | Exports | Imports | PageRank | Betweenness |\n"
                "|---|---|---|---|---|")
    for b in BASKETS:
        for y in out["years"]:
            s = t[(t.year == y) & (t.basket == b) & (t.usd >= MIN_LINK)]
            g, m = measure(s)
            top = m.sort_values("total", ascending=False)
            keep = list(top.index[:40])
            if "SGP" not in keep:
                keep.append("SGP")
            drawn = set(top.index[:NODES_SHOWN]) | {"SGP"}
            links = s[s.iso_o.isin(drawn) & s.iso_d.isin(drawn)]
            links = links.nlargest(LINKS_SHOWN, "usd")
            out["names"].update({n: names[n] for n in keep})
            out["slices"][f"{b}|{y}"] = {
                "countries": len(g), "links": g.number_of_edges(),
                "density": round(nx.density(g), 4),
                "nodes": [{"id": n, **{
                    k: (round(float(v), 5) if k in ("betweenness", "pagerank")
                        else int(v)) for k, v in m.loc[n].items()}}
                    for n in keep],
                "edges": [[r.iso_o, r.iso_d, round(r.usd)]
                          for r in links.itertuples()]}
            if b == "core":
                q = m.loc["SGP"]
                add_summary(f"| {y} | {q.rank_exports:.0f} | "
                            f"{q.rank_imports:.0f} | {q.rank_pagerank:.0f} | "
                            f"{q.rank_betweenness:.0f} |")
    (DATA / f"network{VIEW}.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")


if __name__ == "__main__":
    main()
