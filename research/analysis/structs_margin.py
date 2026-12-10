"""SPY real quotes: which short structure earns most per dollar of Reg-T margin, under the v4 rule?"""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/fintech535/research/analysis"); sys.path.insert(0, ".")
import loop as L
from book import piv
from protocol import at
from sizing import cp, st
from leverage import rf_m, summarize
hb, ha = piv("legs_bid.pkl"), piv("legs_ask.pkl")
Lg = pd.read_pickle("legs_bid.pkl"); from structs import tag; Lg = tag(Lg)
pr = Lg.pivot_table(index="entry", columns="leg", values="prem", aggfunc="first").div(Lg.groupby("entry")["S0"].first() * 100, axis=0)
idx = hb.index
sw = ~(at("dep_pct", idx) > .8); sp = at("vix_off_peak", idx) > -0.001; tr = L.lag["trend_up"].reindex(idx).fillna(0).astype(bool)
size = (((L.med / L.lag["atm"]) ** 2).clip(.25, 2).reindex(idx) * (2 * cp.reindex(idx)).clip(0, 2).fillna(1)).clip(upper=2)
sell = sw & tr & ~sp
longp = -(ha.atmC + ha.atmP); long_m = (pr.atmC + pr.atmP)          # spike buys: ATM straddle at the ask, margin = premium
S = {"ATM straddle": (["atmC", "atmP"], lambda p: 0.20 + p.atmC + p.atmP),
     "95/105 strangle": (["p95", "c105"], lambda p: 0.15 + p.p95 + p.c105),
     "90/110 strangle": (["p90", "c110"], lambda p: 0.10 + p.p90 + p.c110),
     "95 put only": (["p95"], lambda p: 0.15 + p.p95),
     "95 put + ATM call": (["p95", "atmC"], lambda p: 0.20 + p.atmC + p.p95)}
common = hb[["atmC", "atmP", "p95", "c105"]].dropna().index
rows = []
for name, (legs, mf) in S.items():
    pnl = hb[legs].sum(axis=1, min_count=len(legs)); mrg = mf(pr)
    ok = pnl.notna() & mrg.notna()
    for tag_, sub in [("all", ok), ("common", ok & idx.isin(common))]:
        x = (pnl * size).where(sell & sub, 0.0) + longp.fillna(0).where(sp, 0.0)
        mg_e = (mrg * size).where(sell & sub, 0.0) + long_m.fillna(0).where(sp, 0.0)
        mg = mg_e.rolling(4, min_periods=1).sum(); lam = 0.5 / mg.max()
        xm = (x * lam).groupby(x.index.to_period("M")).sum()
        r = summarize(f"{name} [{tag_}]", xm, mg * lam, pd.Series(1.0, index=idx)); r["trades"] = int((sell & sub).sum())
        r["sharpe_per_trade_unit"] = st(x.groupby(x.index.to_period("M")).sum() / 4)["sharpe"]; rows.append(r)
print(pd.DataFrame(rows).set_index("book").drop(columns=["trades_trimmed"]).T.to_string())
