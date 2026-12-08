import os
"""v4 rule on other underlyings with real quotes (sell at bid, buy at ask, delta-hedged daily, settle at intrinsic)."""
import math, sys, numpy as np, pandas as pd
from statistics import NormalDist
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "final-thesis", "src")); import tracker as T
from protocol import at, stats
N_ = NormalDist().cdf
import os
D = os.environ.get("RESEARCH_DATA", "research/data/")
QY = {"GLD": 0.0, "TLT": 0.038, "QQQ": 0.006, "IWM": 0.013, "SPY": 0.013}
def bs(S, K, T_, v, cp, r, q):
    if T_ <= 0 or v <= 0: return (max(S - K, 0.0), 1.0 if S > K else 0.0) if cp == "C" else (max(K - S, 0.0), -1.0 if S < K else 0.0)
    d1 = (math.log(S / K) + (r - q + v * v / 2) * T_) / (v * math.sqrt(T_)); d2 = d1 - v * math.sqrt(T_)
    if cp == "C": return S * math.exp(-q * T_) * N_(d1) - K * math.exp(-r * T_) * N_(d2), math.exp(-q * T_) * N_(d1)
    return K * math.exp(-r * T_) * N_(-d2) - S * math.exp(-q * T_) * N_(-d1), -math.exp(-q * T_) * N_(-d1)
def ivol(px, S, K, T_, cp, r, q):
    intr = max(S - K, 0.0) if cp == "C" else max(K - S, 0.0)
    if not np.isfinite(px) or T_ <= 0 or px <= intr * 0.999: return np.nan
    lo, hi = 0.01, 3.0
    for _ in range(55):
        m = (lo + hi) / 2
        if bs(S, K, T_, m, cp, r, q)[0] > px: hi = m
        else: lo = m
    return (lo + hi) / 2
def leg(q_, S, entry, ex, K, cp, r, q, price):
    days = S.loc[entry:ex].index
    if len(days) < 10 or entry not in q_.index or days[-1] < ex - pd.Timedelta(days=3): return np.nan
    b, a = q_.loc[entry, "BID"], q_.loc[entry, "ASK"]
    if not (b > 0 and a >= b): return np.nan
    v = ivol((a + b) / 2, S[entry], K, (ex - entry).days / 365, cp, r, q)
    if not np.isfinite(v): return np.nan
    cash, h, prev = (b if price == "bid" else a) * 100, 0.0, None
    for t in days:
        St = S[t]
        if prev is not None: cash += h * S[prev] * q / 252
        T_ = (ex - t).days / 365
        if t == days[-1]:
            pay = (max(St - K, 0) if cp == "C" else max(K - St, 0)) * 100
            return (cash + h * St - pay) / (S[entry] * 100)
        if t in q_.index and q_.loc[t, "BID"] > 0 and q_.loc[t, "ASK"] >= q_.loc[t, "BID"]:
            vv = ivol((q_.loc[t, "BID"] + q_.loc[t, "ASK"]) / 2, St, K, T_, cp, r, q); v = vv if np.isfinite(vv) else v
        tgt = bs(St, K, T_, v, cp, r, q)[1] * 100
        cash -= (tgt - h) * St + abs(tgt - h) * 0.01; h = tgt; prev = t
    return np.nan
def root_trades(root):
    px = pd.read_csv(D + f"{root}.csv", index_col=0, parse_dates=True); px.index = pd.to_datetime(px.index).normalize()
    S = pd.to_numeric(px["TRDPRC_1"], errors="coerce").dropna()
    o = pd.read_csv(D + f"{root.lower()}_options.csv.gz", parse_dates=["date", "entry", "expiry"])
    o["date"] = o["date"].dt.normalize()
    rr = (pd.read_pickle("panel.pkl")["DGS3MO"].ffill() / 100).fillna(0.02)
    rows = []
    for (e, ex, cp), g in o.groupby(["entry", "expiry", "cp"]):
        g = g.set_index("date")[["BID", "ASK"]].apply(pd.to_numeric, errors="coerce")
        K = float(o[(o.entry == e) & (o.cp == cp)]["K"].iloc[0]); r = float(rr.asof(e))
        rows.append(dict(entry=e, cp=cp, short=leg(g, S, e, ex, K, cp, r, QY[root], "bid"), long=-leg(g, S, e, ex, K, cp, r, QY[root], "ask")))
    t = pd.DataFrame(rows).pivot_table(index="entry", columns="cp", values=["short", "long"], aggfunc="first")
    return pd.DataFrame({"short": t["short"]["C"] + t["short"]["P"], "long": t["long"]["C"] + t["long"]["P"]}).dropna(), S
def root_iv(root):
    iv = pd.read_csv(D + f"{root}ATMIV.csv", index_col=0, parse_dates=True); iv.index = pd.to_datetime(iv.index).normalize()
    iv = iv[["30D_A_IM_C", "30D_A_IM_P"]].apply(pd.to_numeric, errors="coerce").mean(axis=1)
    iv = iv.where(iv > 2); med = iv.rolling(21, min_periods=5).median()
    return iv.where((iv / med).between(0.4, 2.5) | med.isna()).ffill(limit=5)
