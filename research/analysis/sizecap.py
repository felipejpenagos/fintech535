"""Cap the per-trade size multiplier (now up to 2 x 2 = 4) so the margin peak shrinks, then scale the base up to the same 50% peak margin."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/fintech535/research/analysis"); sys.path.insert(0, ".")
from sizing import M, W, SZ, SL, walk, invvol, st
from leverage import rf_m, summarize
wts = walk(M, invvol); per_w = wts.reindex(W.index.to_period("M")); per_w.index = W.index
unit = {k: (SL[k].reindex(W.index).fillna(0) / SZ[k].reindex(W.index).replace(0, np.nan)).fillna(0) for k in W}
szs = {k: SZ[k].reindex(W.index).fillna(0) for k in W}
def book(cap_sz, peak=0.5, mfac=0.24, power=1.0):
    notl = {k: 3 * per_w[k] / 4 * (szs[k] ** power).clip(upper=cap_sz) for k in W}
    pnl = sum(notl[k] * unit[k] for k in W)
    mg = sum(notl[k] for k in W).rolling(4, min_periods=1).sum() * mfac
    lam = peak / mg.max()
    x = (pnl * lam); x = x.groupby(x.index.to_period("M")).sum()
    return x, mg * lam, pd.Series(1.0, index=W.index), lam
rows = []
for c in [4, 3, 2, 1.5, 1.0]:
    x, mg, tr, lam = book(c); r = summarize(f"size cap {c}", x, mg, tr); r["base_leverage"] = round(lam, 2); rows.append(r)
x, mg, tr, lam = book(4, power=0.5); r = summarize("sqrt(size), no cap", x, mg, tr); r["base_leverage"] = round(lam, 2); rows.append(r)
print(pd.DataFrame(rows).set_index("book").drop(columns=["trades_trimmed"]).T.to_string())
