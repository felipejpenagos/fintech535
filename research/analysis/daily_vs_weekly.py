"""Same total notional, spread over daily entries (1/5 each) instead of one Friday entry: simulation 2006-2026."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/fintech535/research/analysis")
import synth, loop as L
from disp import prem_frac
from sizing import v4, st, overlay_vt
P = L.p
src = open("/home/claude/research/synth.py").read().replace('freq="W-FRI"', 'freq=FREQ').replace("def run(p,", "def run(p, FREQ='W-FRI',")
ns = {}; exec(src, ns)
d = ns["run"](P, FREQ="B").dropna(); d = d[~d.index.duplicated()]
cst = 0.015 * prem_frac(P["atm"]).reindex(d.index)
x, *_ = v4(dict(short=d - cst, long=-(d + cst) - cst))
md = x.groupby(x.index.to_period("M")).sum() / 20          # ~20 daily entries alive = one straddle open
syn = L.syn; c2 = 0.015 * prem_frac(P["atm"]).reindex(syn.index)
w, *_ = v4(dict(short=syn - c2, long=-(syn + c2) - c2)); mw = w.groupby(w.index.to_period("M")).sum() / 4
idx = md.index.intersection(mw.index)
print(pd.DataFrame({"weekly entries": st(mw.loc[idx]), "daily entries": st(md.loc[idx]),
                    "weekly 2015-26": st(mw.loc[idx][mw.loc[idx].index >= "2015-01"]), "daily 2015-26": st(md.loc[idx][md.loc[idx].index >= "2015-01"])}).T.to_string())
print("monthly corr", round(np.corrcoef(md.loc[idx], mw.loc[idx])[0, 1], 2))
pd.to_pickle(x, "/home/claude/research/synth_daily_v4.pkl")
