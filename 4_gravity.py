"""Step 4. Structural gravity model.

Main model: Poisson (PPML) with exporter-year and importer-year fixed effects,
following Head & Mayer (2014) and Anderson (2011). OLS in logs and Gamma PML
are reported alongside, as Head & Mayer recommend.
"""
import json
import sys

import numpy as np
import pandas as pd
import pyfixest as pf

from common import BASKETS, DATA, WORK, add_summary

VIEW = "_hub" if "hub" in sys.argv[1:] else ""   # which data to use
X = ["ln_dist", "contig", "comlang_off", "rta"]
RHS = " + ".join(X)


def tidy(fit):
    t = fit.tidy()
    return {v: [round(float(t.loc[v, "Estimate"]), 3),
                round(float(t.loc[v, "Std. Error"]), 3)]
            for v in X if v in t.index}


def make_sweeper(d):
    """Return a function that removes exporter-year and importer-year effects.

    Each year is separate, so the projection is exact and small.
    """
    blocks = []
    for _, rows in d.groupby("year").indices.items():
        o = pd.factorize(d.iso_o.to_numpy()[rows])[0]
        m = pd.factorize(d.iso_d.to_numpy()[rows])[0]
        n = o.max() + 1
        k = n + m.max() + 1
        cross = np.zeros((k, k))
        np.add.at(cross, (o, o), 1)
        np.add.at(cross, (n + m, n + m), 1)
        np.add.at(cross, (o, n + m), 1)
        np.add.at(cross, (n + m, o), 1)
        blocks.append((rows, o, n + m, k, np.linalg.pinv(cross,
                                                       hermitian=True)))

    def sweep(M):
        out = M.copy()
        for rows, o, m, k, inv in blocks:
            tot = np.zeros((k, M.shape[1]))
            np.add.at(tot, o, M[rows])
            np.add.at(tot, m, M[rows])
            fe = inv @ tot
            out[rows] -= fe[o] + fe[m]
        return out
    return sweep


def gamma_pml(d):
    """Gamma PML, log link, two-way fixed effects, clustered by pair."""
    y = d.usd.to_numpy() / d.usd.mean()
    x = d[X].to_numpy(float)
    sweep = make_sweeper(d)
    xt = sweep(x)
    bread = np.linalg.inv(xt.T @ xt)

    def fit(z):                       # least squares with fixed effects
        zt = sweep(z[:, None])[:, 0]
        beta = bread @ (xt.T @ zt)
        return beta, z - (zt - xt @ beta)

    def loss(eta):
        r = np.log(y) - eta
        return np.sum(np.exp(np.minimum(r, 700)) - r)

    beta, eta = fit(np.log(y))        # start from OLS
    current = loss(eta)
    for _ in range(1000):
        r = y * np.exp(-eta)
        new_beta, target = fit(eta + r - 1)
        # Never move a prediction by more than e^3 at once, then shorten
        # the step until it improves.
        step = min(1.0, 3 / np.abs(target - eta).max())
        while loss(eta + step * (target - eta)) > current and step > 1e-8:
            step /= 2
        eta = eta + step * (target - eta)
        updated = loss(eta)
        done = np.abs(new_beta - beta).max() < 1e-5 and \
            abs(current - updated) < 1e-9 * abs(current)
        beta, current = new_beta, updated
        if done:
            break
    else:
        raise RuntimeError("did not converge")
    score = pd.DataFrame(xt * (y * np.exp(-eta) - 1)[:, None]).groupby(
        d.pair.to_numpy()).sum().to_numpy()
    se = np.sqrt(np.diag(bread @ (score.T @ score) @ bread))
    return {v: [round(float(b), 3), round(float(s), 3)]
            for v, b, s in zip(X, beta, se)}


def main():
    p = pd.read_pickle(WORK / f"panel{VIEW}.pkl")
    t = pd.read_pickle(WORK / f"trade{VIEW}.pkl")
    names = dict(zip(t.iso_o, t.name_o)) | dict(zip(t.iso_d, t.name_d))
    out = {"years": sorted(int(y) for y in p.year.unique()), "names": {},
           "gravity_last_year": int(
               (WORK / "gravity_last_year.txt").read_text()),
           "codes": {}, "models": {}, "distance_by_year": {}, "singapore": {}}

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
            add_summary(f"Gamma PML failed for {b}: {exc}")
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

        add_summary(f"## Gravity {VIEW or '_producer'}: {b}\n\n| Variable | PPML | OLS | Gamma |"
                    "\n|---|---|---|---|")
        for v in X:
            c = [f"{m[v][0]:.2f} ({m[v][1]:.2f})" if m and v in m else "n/a"
                 for m in models.values()]
            add_summary(f"| {v} | " + " | ".join(c) + " |")
        add_summary("")

    codes = dict(zip(t.iso_o, t.code_o)) | dict(zip(t.iso_d, t.code_d))
    out["codes"] = {n: int(codes[n]) for n in out["names"]}

    (DATA / f"gravity{VIEW}.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")


if __name__ == "__main__":
    main()
