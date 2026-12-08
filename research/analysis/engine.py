"""Delta-hedged short option backtest on real SPY option quotes (LSEG daily bid/ask), 2015-2026.
Each Friday: sell 1 contract per leg at the entry close, hedge daily with SPY at the close using the
Black-Scholes delta at that leg's own implied vol, hold to expiry, settle at intrinsic."""
import math
import numpy as np, pandas as pd
from statistics import NormalDist
from load import panel, D
N_ = NormalDist().cdf
Q = 0.015                      # SPY dividend yield, accrued daily on the hedge
HEDGE_COST = 0.01              # $ per SPY share traded (half-spread + fees)

def bs(S, K, T, r, v, cp):
    if T <= 0 or v <= 0:
        return max(S - K, 0) if cp == "C" else max(K - S, 0), (1.0 if S > K else 0.0) if cp == "C" else (-1.0 if S < K else 0.0)
    d1 = (math.log(S / K) + (r - Q + v * v / 2) * T) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    if cp == "C":
        return S * math.exp(-Q * T) * N_(d1) - K * math.exp(-r * T) * N_(d2), math.exp(-Q * T) * N_(d1)
    return K * math.exp(-r * T) * N_(-d2) - S * math.exp(-Q * T) * N_(-d1), -math.exp(-Q * T) * N_(-d1)

def iv(price, S, K, T, r, cp):
    lo, hi = 0.01, 3.0
    intrinsic = max(S - K, 0) if cp == "C" else max(K - S, 0)
    if price <= intrinsic * 0.999 or T <= 0:
        return np.nan
    for _ in range(60):
        m = (lo + hi) / 2
        if bs(S, K, T, r, m, cp)[0] > price: hi = m
        else: lo = m
    return (lo + hi) / 2

def load():
    p = panel()
    o = pd.read_csv(D + "spy_options.csv.gz", parse_dates=["date", "entry", "expiry"])
    o["date"] = o["date"].dt.tz_localize(None).dt.normalize() if o["date"].dt.tz is not None else o["date"].dt.normalize()
    for c in ["BID", "ASK", "TRDPRC_1"]:
        o[c] = pd.to_numeric(o[c], errors="coerce")
    o["mid"] = np.where((o.BID > 0) & (o.ASK >= o.BID), (o.BID + o.ASK) / 2, np.nan)
    return p, o

def leg_path(g, p, fill="mid", beta=None):
    """P&L of one short contract (100 sh), hedged daily. g: rows of one RIC. Returns dict or None."""
    g = g.sort_values("date").set_index("date")
    entry, ex, K, cp = g["entry"].iloc[0], g["expiry"].iloc[0], float(g["K"].iloc[0]), g["cp"].iloc[0]
    days = p.loc[entry:ex].index
    if len(days) < 10 or entry not in g.index or ex not in p.index:
        return None
    S = p["spy"]; r = (p["DGS3MO"].ffill() / 100).fillna(0.02)
    b, a, m = g.loc[entry, "BID"], g.loc[entry, "ASK"], g.loc[entry, "mid"]
    if not (np.isfinite(m) and b > 0 and np.isfinite(a)):
        return None
    px0 = {"mid": m, "bid": b, "ask": a, "mid_less_quarter": m - 0.25 * (a - b)}[fill]
    T0 = (ex - entry).days / 365
    v0 = iv(m, S[entry], K, T0, r[entry], cp)
    if not np.isfinite(v0):
        return None
    cash = px0 * 100; hedge = 0.0; vol = v0; prev = entry; hedge_cost = 0.0; div = 0.0; marks = {}
    for t in days:
        St = S[t]
        if t != entry:
            div += hedge * S[prev] * Q / 252
        if t == ex:
            break
        T = (ex - t).days / 365
        mt = g["mid"].get(t, np.nan)
        if np.isfinite(mt):
            vv = iv(mt, St, K, T, r[t], cp)
            if np.isfinite(vv): vol = vv
        delta = bs(St, K, T, r[t], vol, cp)[1]
        if beta is not None and np.isfinite(beta.get(t, np.nan)) and T > 0:   # minimum-variance delta: + vega * dvol/dS
            d1 = (math.log(St / K) + (r[t] - Q + vol * vol / 2) * T) / (vol * math.sqrt(T))
            vega = St * math.exp(-Q * T) * math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) * math.sqrt(T)
            delta += vega * beta[t] / St
        target = delta * 100                          # short option: hold +delta*100 shares
        hedge_cost += abs(target - hedge) * HEDGE_COST
        cash -= (target - hedge) * St
        hedge = target; prev = t
        at_ = g["ASK"].get(t, np.nan); bt_ = g["BID"].get(t, np.nan)
        buyback = at_ if np.isfinite(at_) and at_ > 0 else (mt if np.isfinite(mt) else bs(St, K, T, r[t], vol, cp)[0])
        sellback = bt_ if np.isfinite(bt_) and bt_ > 0 else (mt if np.isfinite(mt) else bs(St, K, T, r[t], vol, cp)[0])
        marks[t] = (cash + hedge * St - buyback * 100 - hedge_cost + div, cash + hedge * St - sellback * 100 - hedge_cost + div)
    Sx = S[ex]
    payoff = (max(Sx - K, 0) if cp == "C" else max(K - Sx, 0)) * 100
    pnl_hedged = cash + hedge * Sx - payoff - hedge_cost + div
    pnl_naked = px0 * 100 - payoff
    rv = np.log(S.loc[entry:ex]).diff().dropna()
    return dict(entry=entry, expiry=ex, K=K, cp=cp, S0=S[entry], iv0=v0, prem=px0 * 100, spread=(a - b) * 100,
                pnl=pnl_hedged, naked=pnl_naked, rv=float(np.sqrt(252 * (rv ** 2).mean())), mny=K / S[entry], marks=marks)

def vol_beta(p, win=504):
    """d(ATM vol)/d(log return), rolling two years, known the day before (no look-ahead)."""
    r = np.log(p["spx"]).diff(); dv = (p["atm"] / 100).diff()
    return (dv.rolling(win, min_periods=250).cov(r) / r.rolling(win, min_periods=250).var()).shift(1)

def run(fill="mid", hedge="bs"):
    p, o = load()
    beta = vol_beta(p) if hedge == "mv" else None
    rows = []
    for ric, g in o.groupby("ric"):
        res = leg_path(g, p, fill, beta)
        if res: rows.append(res)
    return pd.DataFrame(rows)
