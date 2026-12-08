import math, numpy as np, pandas as pd
from synth import straddle
import os
D = os.environ.get("RESEARCH_DATA", "research/data/")
def clean_iv(s):
    s = s.where(s > 5); med = s.rolling(21, min_periods=5).median()
    return s.where((s / med).between(0.4, 2.5) | med.isna()).ffill(limit=5)
def hedged(S, iv, entries, days=28, min_len=None):
    """Short ATM straddle P&L (fraction of notional) per entry, delta-hedged daily at the day's ATM vol."""
    out = {}; idx = S.dropna().index
    for e in entries:
        if e not in idx or not np.isfinite(iv.get(e, np.nan)): continue
        path = idx[(idx >= e) & (idx <= e + pd.Timedelta(days=days))]
        if len(path) < (min_len or (15 if days > 10 else 4)): continue
        ex = path[-1]; K = S[e]; v = iv[e] / 100
        prem, d = straddle(S[e], K, (ex - e).days / 365, v); cash = prem; h = 0.0
        for t in path[:-1]:
            vt = iv.get(t, np.nan); v = vt / 100 if np.isfinite(vt) else v
            _, d = straddle(S[t], K, (ex - t).days / 365, v); cash -= (d - h) * S[t]; h = d
        out[e] = (cash + h * S[ex] - abs(S[ex] - K)) / S[e]
    return pd.Series(out)
def prem_frac(iv, days=28): return 2 * 0.3989 * (iv / 100) * math.sqrt(days / 365)
