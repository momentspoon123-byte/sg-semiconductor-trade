"""Step 4. Structural gravity model.

Main model: Poisson (PPML) with exporter-year and importer-year fixed effects,
following Head & Mayer (2014) and Anderson (2011). OLS in logs and Gamma PML
are reported alongside, as Head & Mayer recommend.
"""
import json

import numpy as np
import pandas as pd
import pyfixest as pf

from common import BASKETS, DATA, WORK, add_summary

X = ["ln_dist", "contig", "comlang_off", "rta"]
RHS = " + ".join(X)


def tidy(fit):
    t = fit.tidy()
    return {v: [round(float(t.loc[v, "Estimate"]), 3),
                round(float(t.loc[v, "Std. Error"]), 3)]
            for v in X if v in t.index}


def demean(M, groups, tol=1e-9, max_iter=3000):
    """Sweep out several sets of fixed effects by alternating projections."""
    M = M.copy()
    counts = [np.bincount(g) for g in groups]
    for _ in range(max_iter):
        biggest = 0.0
        for g, n in zip(groups, counts):
            means = np.column_stack(
                [np.bincount(g, M[:, c]) / n for c in range(M.shape[1])])
            M -= means[g]
            biggest = max(biggest, np.abs(means).max())
        if biggest < tol:
            return M
    raise RuntimeError("fixed effects did not converge")


def gamma_pml(d):
    """Gamma PML, log link, two-way fixed effects, clustered by pair."""
    y = d.usd.to_numpy() / d.usd[d.usd > 0].mean()
    x = d[X].to_numpy(float)
    groups = [pd.factorize(d[c])[0] for c in ("exp_year", "imp_year")]
    mu = (y + y.mean()) / 2
    beta = np.zeros(len(X))
    for _ in range(300):
        eta = np.log(mu)
        z = eta + (y - mu) / mu
        dm = demean(np.column_stack([z, x]), groups, tol=1e-7)
        zt, xt = dm[:, 0], dm[:, 1:]
        new = np.linalg.lstsq(xt, zt, rcond=None)[0]
        eta = z - (zt - xt @ new)
        mu = np.exp(np.clip(eta, -30, 30))
        step, beta = np.abs(new - beta).max(), new
        if step < 1e-6:
            break
    else:
        raise RuntimeError("did not converge")
    bread = np.linalg.inv(xt.T @ xt)
    score = pd.DataFrame(xt * ((y - mu) / mu)[:, None]).groupby(
        d.pair.to_numpy()).sum().to_numpy()
    se = np.sqrt(np.diag(bread @ (score.T @ score) @ bread))
    return {v: [round(float(b), 3), round(float(s), 3)]
            for v, b, s in zip(X, beta, se)}


def main():
    p = pd.read_pickle(WORK / "panel.pkl")
    t = pd.read_pickle(WORK / "trade.pkl")
    names = dict(zip(t.iso_o, t.name_o)) | dict(zip(t.iso_d, t.name_d))
    out = {"years": sorted(int(y) for y in p.year.unique()), "names": {},
           "gravity_last_year": int(
               (WORK / "gravity_last_year.txt").read_text()),
           "models": {}, "distance_by_year": {}, "singapore": {}}

    for b in BASKETS:
        d = p[p.basket == b].copy()
        d["exp_year"] = d.iso_o + "_" + d.year.astype(str)
        d["imp_year"] = d.iso_d + "_" + d.year.astype(str)
        d["pair"] = d.iso_o + "_" + d.iso_d
        d["musd"] = d.usd / 1e6
        fe = "exp_year + imp_year"
        ppml = pf.fepois(f"musd ~ {RHS} | {fe}", d, vcov={"CRV1": "pair"})
        pos = d[d.usd > 0].assign(ln_usd=lambda q: np.log(q.usd))
        ols = pf.feols(f"ln_usd ~ {RHS} | {fe}", pos, vcov={"CRV1": "pair"})
        models = {"PPML": tidy(ppml), "OLS": tidy(ols)}
        # Gamma without zeros: very many zeros make it unstable (Head &
        # Mayer, section 5.2), so compare it with OLS on the same sample.
        try:
            models["Gamma"] = gamma_pml(pos.reset_index(drop=True))
        except (RuntimeError, np.linalg.LinAlgError) as exc:
            models["Gamma"] = None
            print("Gamma PML:", exc)
        out["models"][b] = {"estimates": models, "n_ppml": int(ppml._N),
                            "n_positive": int(ols._N),
                            "share_zero": round(float((d.usd == 0).mean()), 3)}

        out["distance_by_year"][b] = {}
        for y, q in d.groupby("year"):
            f = pf.fepois("musd ~ " + RHS + " | iso_o + iso_d", q,
                          vcov="hetero")
            out["distance_by_year"][b][int(y)] = tidy(f)["ln_dist"]

        used = ppml._data.copy()
        used["pred"] = np.asarray(ppml.predict(type="response")).ravel()
        used = used[["iso_o", "iso_d", "year", "musd", "pred"]]
        for flow, me, other in (("X", "iso_o", "iso_d"),
                                ("M", "iso_d", "iso_o")):
            s = used[used[me] == "SGP"]
            # Fixed effects force these totals to match; if not, stop.
            gap = (s.groupby("year").musd.sum() /
                   s.groupby("year").pred.sum() - 1).abs().max()
            if gap > 0.01:
                raise SystemExit(f"Singapore {b} {flow} totals off by {gap:.1%}")
            for y, q in s.groupby("year"):
                q = q[(q.musd >= 1) | (q.pred >= 1)].nlargest(60, "pred")
                out["singapore"][f"{b}|{flow}|{y}"] = [
                    [r[other], round(r["musd"], 2), round(r["pred"], 2)]
                    for r in q.to_dict("records")]
                out["names"].update({n: names[n] for n in q[other]})

        add_summary(f"## 4. Gravity: {b}\n\n| Variable | PPML | OLS | Gamma |"
                    "\n|---|---|---|---|")
        for v in X:
            c = [f"{m[v][0]:.2f} ({m[v][1]:.2f})" if m and v in m else "n/a"
                 for m in models.values()]
            add_summary(f"| {v} | " + " | ".join(c) + " |")
        add_summary("")

    (DATA / "gravity.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")


if __name__ == "__main__":
    main()
