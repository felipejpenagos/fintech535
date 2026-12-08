import numpy as np, pandas as pd
def tag(L):
    L = L.copy()
    m = L["mny"]
    L["leg"] = np.select([(L.cp=="C")&(m.between(.985,1.015)), (L.cp=="P")&(m.between(.985,1.015)),
                          (L.cp=="P")&(m.between(.93,.97)), (L.cp=="P")&(m.between(.88,.92)),
                          (L.cp=="C")&(m.between(1.03,1.07)), (L.cp=="C")&(m.between(1.08,1.12))],
                         ["atmC","atmP","p95","p90","c105","c110"], "other")
    return L[L.leg!="other"]
STRUCT = {   # (leg, sign): +1 short, -1 long
    "ATM straddle (hedged)":   ([("atmC",1),("atmP",1)], "pnl"),
    "95/105 strangle (hedged)":([("p95",1),("c105",1)], "pnl"),
    "95 put (hedged)":         ([("p95",1)], "pnl"),
    "105 call (hedged)":       ([("c105",1)], "pnl"),
    "90 put (hedged)":         ([("p90",1)], "pnl"),
    "Put spread 95/90, hedged":([("p95",1),("p90",-1)], "pnl"),
    "Iron condor 90/95-105/110 (unhedged)": ([("p95",1),("p90",-1),("c105",1),("c110",-1)], "naked"),
    "ATM straddle (unhedged)": ([("atmC",1),("atmP",1)], "naked"),
    "95 put (unhedged, put-write)": ([("p95",1)], "naked"),
}
def build(L):
    L = tag(L)
    w = {k: L.pivot_table(index="entry", columns="leg", values=k, aggfunc="first") for k in ["pnl","naked","prem","spread","S0","iv0","rv"]}
    S0 = L.groupby("entry")["S0"].first()
    out = {}
    for name, (legs, col) in STRUCT.items():
        need = [l for l, _ in legs]
        tab = w[col]
        if not all(l in tab for l in need): continue
        ok = tab[need].notna().all(axis=1)
        pnl = sum(s * tab[l] for l, s in legs)[ok]
        out[name] = pnl / (S0[ok] * 100)          # P&L as a fraction of one contract's notional
    return pd.DataFrame(out), w, S0
def stats(x, per_year=52):
    x = x.dropna()
    # weekly entries overlap 4x: annualise from the mean weekly-entry return; Sharpe from monthly sums of entries / 4
    m = x.groupby(x.index.to_period("M")).sum() / 4
    return dict(n=len(x), mean_bp=round(x.mean()*1e4,1), hit=round((x>0).mean(),2), worst_bp=round(x.min()*1e4,0),
                ann_ret_pct=round(m.mean()*12*100,2), ann_vol_pct=round(m.std()*np.sqrt(12)*100,2),
                sharpe=round(m.mean()/m.std()*np.sqrt(12),2) if m.std()>0 else np.nan,
                maxdd_pct=round(((m.cumsum()-m.cumsum().cummax()).min())*100,2), months=len(m))
