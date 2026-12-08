"""Delta-hedged short ATM straddle simulated on SPX with LSEG's daily 30-day ATM implied vol (2006-2026).
Same mechanics as the real-quote engine: weekly entry, 28 calendar days, daily BS hedge, settle at intrinsic."""
import math, numpy as np, pandas as pd
from statistics import NormalDist
N_ = NormalDist().cdf
def straddle(S, K, T, v, r=0.0):
    if T <= 0: return abs(S - K), (1.0 if S > K else -1.0)
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    c = S * N_(d1) - K * math.exp(-r * T) * N_(d2); pu = c - S + K * math.exp(-r * T)
    return c + pu, 2 * N_(d1) - 1
def run(p, haircut=0.0, start="2006-06-01", iv_col="atm"):
    S = p["spx"]; iv = (p[iv_col] - haircut) / 100
    fr = [d for d in pd.date_range(start, p.index[-1], freq="W-FRI")]
    idx = p.index; out = {}
    for f in fr:
        e = idx[idx <= f]
        if not len(e) or (f - e[-1]).days > 3: continue
        e = e[-1]; ex_target = f + pd.Timedelta(days=28)
        path = idx[(idx >= e) & (idx <= ex_target)]
        if path[-1] < ex_target - pd.Timedelta(days=3) or not np.isfinite(iv[e]): continue
        ex = path[-1]; K = S[e]; T0 = (ex - e).days / 365
        prem, d = straddle(S[e], K, T0, iv[e]); cash = prem; h = 0.0
        for t in path[:-1]:
            v = iv[t] if np.isfinite(iv[t]) else v
            _, d = straddle(S[t], K, (ex - t).days / 365, v)
            cash -= (d - h) * S[t]; h = d
        cash += h * S[ex] - abs(S[ex] - K)
        out[e] = cash / S[e]
    return pd.Series(out)
