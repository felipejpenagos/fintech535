"""How big can the book be? Reg-T margin on short straddles ~ 20% of notional + premium (~24% total); long straddle = premium (~5%).
Cap: peak margin at entry <= 50% of capital (a 2x margin jump in a crash still fits). Cash/collateral earns the 3-month T-bill."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/fintech535/research/analysis"); sys.path.insert(0, ".")
import loop as L
from sizing import M, W, SZ, SL, walk, invvol, eq, st, v4, overlay_dd
from disp import prem_frac
P = L.p
rf_m = (P["DGS3MO"].ffill() / 100).resample("ME").mean(); rf_m.index = rf_m.index.to_period("M"); rf_m = rf_m / 12

def margin_path(wts, lam):
    """Margin as a fraction of capital each week. wts: monthly sleeve weights; lam: base notional open / capital per unit of book."""
    mg = pd.Series(0.0, index=W.index)
    for k in W:
        sz = SZ[k].reindex(W.index).fillna(0); pn = SL[k].reindex(W.index).fillna(0)
        buy = (sz == 1.0) & (pn != 0) & False
        wk = wts[k].reindex(W.index.to_period("M")).values
        per = lam * 3 * wk / 4 * sz * 0.24
        mg += per.rolling(4, min_periods=1).sum()
    return mg

def run(name, wfn, cap=0.5, dd=False):
    wts = walk(M, wfn); b = (M * wts).sum(axis=1) * 3
    m1 = margin_path(wts, 1.0); lam = cap / m1.max()
    x = lam * (overlay_dd(b) if dd else b)
    tot = x + rf_m.reindex(x.index).fillna(0)
    eqc = (1 + tot).cumprod(); yrs = len(tot) / 12
    return dict(book=name, leverage=round(lam, 2), open_notional_x=round(lam * 3, 1), avg_margin=f"{m1.mean() * lam:.0%}", peak_margin=f"{m1.max() * lam:.0%}",
                excess_ret=round(x.mean() * 1200, 1), tbill=round(rf_m.reindex(x.index).mean() * 1200, 1),
                cagr=round((eqc.iloc[-1] ** (1 / yrs) - 1) * 100, 1), vol=round(tot.std() * np.sqrt(12) * 100, 1),
                sharpe_excess=round(x.mean() / x.std() * np.sqrt(12), 2), maxdd=round(((eqc / eqc.cummax()) - 1).min() * 100, 1),
                worst_month=round(x.min() * 100, 1),
                cagr_2021_26=round(((1 + tot.loc["2021":]).prod() ** (12 / len(tot.loc["2021":])) - 1) * 100, 1))

if __name__ == "__main__":
    rows = [run("3 ETFs, inverse vol", invvol), run("3 ETFs, inverse vol + drawdown halving", invvol, dd=True),
            run("3 ETFs, inverse vol, cautious (peak margin 35%)", invvol, cap=0.35)]
    print(pd.DataFrame(rows).set_index("book").T.to_string())

def margin_aware(lam, cap=0.5, wfn=invvol, mfac=0.24):
    """Weekly: each sleeve wants lam*3w/4*size of notional; if the new entries would push margin past cap, they are scaled down to fit."""
    wts = walk(M, wfn); per_w = wts.reindex(W.index.to_period("M")); per_w.index = W.index
    unit = {k: (SL[k].reindex(W.index).fillna(0) / SZ[k].reindex(W.index).replace(0, np.nan)).fillna(0) for k in W}
    szs = {k: SZ[k].reindex(W.index).fillna(0) for k in W}
    alive = []; pnl = []; mg = []; trim = []
    for i, t in enumerate(W.index):
        alive = [a for a in alive if a[0] > i - 4]
        used = sum(a[1] for a in alive)
        want = {k: lam * 3 * per_w.loc[t, k] / 4 * szs[k][t] for k in W}
        need = sum(want.values()) * mfac
        f = 1.0 if need <= 0 else min(1.0, max(0.0, cap - used) / need)
        trim.append(f)
        week_pnl = sum(want[k] * f * unit[k][t] for k in W)
        alive.append((i, need * f)); pnl.append(week_pnl); mg.append(used + need * f)
    x = pd.Series(pnl, index=W.index); x = x.groupby(x.index.to_period("M")).sum()
    return x, pd.Series(mg, index=W.index), pd.Series(trim, index=W.index)

def summarize(name, x, mg, trim):
    tot = x + rf_m.reindex(x.index).fillna(0); eqc = (1 + tot).cumprod(); yrs = len(tot) / 12
    return dict(book=name, avg_margin=f"{mg.mean():.0%}", peak_margin=f"{mg.max():.0%}", trades_trimmed=f"{(trim < 0.999).mean():.0%}",
                excess_ret=round(x.mean() * 1200, 1), cagr=round((eqc.iloc[-1] ** (1 / yrs) - 1) * 100, 1), vol=round(tot.std() * np.sqrt(12) * 100, 1),
                sharpe_excess=round(x.mean() / x.std() * np.sqrt(12), 2), maxdd=round(((eqc / eqc.cummax()) - 1).min() * 100, 1),
                worst_month=round(x.min() * 100, 1), s_2015_20=round(x.loc[:"2020"].mean() / x.loc[:"2020"].std() * np.sqrt(12), 2),
                s_2021_26=round(x.loc["2021":].mean() / x.loc["2021":].std() * np.sqrt(12), 2),
                cagr_2021_26=round(((1 + tot.loc["2021":]).prod() ** (12 / len(tot.loc["2021":])) - 1) * 100, 1))

if __name__ == "__main__":
    rows = []
    for lam in [0.36, 0.75, 1.0, 1.5, 2.0, 3.0]:
        rows.append(summarize(f"base {lam}", *margin_aware(lam)))
    print("\n=== margin-aware sizing, cap 50% of capital")
    print(pd.DataFrame(rows).set_index("book").T.to_string())
