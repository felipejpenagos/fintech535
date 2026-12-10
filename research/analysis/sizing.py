"""How much to allocate, and how to split it: tests on real-quote v4 sleeves (2015-2026) and the SPX simulation (2006-2026).
Every weight uses only data before the month it is applied to."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/fintech535/research/analysis")
import loop as L
from protocol import at
from disp import prem_frac
from synth import run as synth_run

P = L.p; LAG = L.lag
cp = P["cor1m"].rolling(252, min_periods=120).rank(pct=True).shift(1)

def v4(B, idx=None):
    """v4 rule on a book of short/long straddle P&L (fraction of notional). Returns pnl and size per entry."""
    s, l = B["short"], B["long"]; idx = s.index
    sw = ~(at("dep_pct", idx) > .8); sp = at("vix_off_peak", idx) > -0.001
    tr = LAG["trend_up"].reindex(idx).fillna(0).astype(bool)
    size = ((L.med / LAG["atm"]) ** 2).clip(.25, 2).reindex(idx) * (2 * cp.reindex(idx)).clip(0, 2).fillna(1)
    sell = sw & tr & ~sp
    pnl = (s * size).where(sell, 0.0) + l.fillna(0).where(sp, 0.0)
    sz = size.where(sell, 0.0) + sp.astype(float)
    return pnl, sz, sell, sp

# ---------- sleeves on real quotes ----------
spy, spy_sz, _, _ = v4(L.REAL)
SL = {"SPY": spy}
SZ = {"SPY": spy_sz}
s4 = pd.read_pickle("/home/claude/research/sleeves_v4.pkl")
for k in ["QQQ", "IWM"]:
    m = pd.read_pickle(f"/home/claude/research/multi_{k}.pkl")
    x = s4[k]; SL[k] = x
    ratio = (x / m["short"].reindex(x.index)).where(x != 0, 0.0)
    SZ[k] = ratio.where(ratio > 0, (x != 0).astype(float)).clip(0, 4)     # sells: the multiplier; buys: 1
W = pd.DataFrame(SL).fillna(0.0)                       # weekly P&L per sleeve, fraction of that week's notional
M = W.groupby(W.index.to_period("M")).sum() / 4        # monthly, per "one straddle open" (4 weekly entries alive)

def st(m):
    m = m.dropna(); eq = m.cumsum()
    return dict(sharpe=round(m.mean() / m.std() * np.sqrt(12), 2), ret=round(m.mean() * 1200, 2), vol=round(m.std() * np.sqrt(12) * 100, 2),
                maxdd=round((eq - eq.cummax()).min() * 100, 2), worst=round(m.min() * 100, 2))

def walk(M, fn, look=36, minlook=12):
    w = []
    for i, t in enumerate(M.index):
        past = M.iloc[max(0, i - look):i]
        w.append(fn(past) if len(past) >= minlook else pd.Series(1 / M.shape[1], index=M.columns))
    return pd.DataFrame(w, index=M.index)

def eq(p): return pd.Series(1 / p.shape[1], index=p.columns)
def invvol(p): v = 1 / p.std(); return v / v.sum()
def bucket(p):
    big = (p["SPY"] + p["QQQ"]) / 2; v = 1 / pd.Series({"big": big.std(), "IWM": p["IWM"].std()}); v /= v.sum()
    return pd.Series({"SPY": v["big"] / 2, "QQQ": v["big"] / 2, "IWM": v["IWM"]})
def minvar(p):
    C = p.cov().values + np.eye(p.shape[1]) * 1e-10; w = np.linalg.solve(C, np.ones(len(C))); w = np.clip(w, 0, None)
    return pd.Series(w / w.sum(), index=p.columns)
def maxsharpe(p):
    C = p.cov().values + np.eye(p.shape[1]) * 1e-10; w = np.linalg.solve(C, p.mean().values); w = np.clip(w, 0, None)
    return pd.Series(w / w.sum(), index=p.columns) if w.sum() > 0 else eq(p)

def book(M, wfn):
    w = walk(M, wfn); return (M * w).sum(axis=1) * 3   # x3: three sleeves each with one straddle open at equal weight

def overlay_vt(m, target=None, look=12, cap=(0.5, 2.0)):
    """Scale the book so its trailing realized vol matches its own long-run trailing vol (past only)."""
    out = []
    for i in range(len(m)):
        past = m.iloc[max(0, i - look):i]; longp = m.iloc[:i]
        if len(past) < 6 or len(longp) < 12: out.append(1.0); continue
        tgt = longp.std() if target is None else target
        out.append(float(np.clip(tgt / past.std(), *cap)))
    return m * pd.Series(out, index=m.index), pd.Series(out, index=m.index)

def overlay_dd(m, k=1.0):
    """Half size while the book is more than k x (trailing annual vol) below its peak."""
    out, eqv, peak = [], 0.0, 0.0
    for i, (t, r) in enumerate(m.items()):
        vol = m.iloc[:i].std() * np.sqrt(12) if i >= 12 else np.inf
        s = 0.5 if (peak - eqv) > k * vol else 1.0
        out.append(r * s); eqv += r * s; peak = max(peak, eqv)
    return pd.Series(out, index=m.index)

if __name__ == "__main__":
    print("=== 1. Splitting across SPY / QQQ / IWM (real quotes, weights from trailing 36 months only)")
    rows = {}
    for name, fn in [("equal notional", eq), ("inverse vol per sleeve", invvol), ("two buckets (current)", bucket),
                     ("min variance", minvar), ("max Sharpe (trailing)", maxsharpe)]:
        b = book(M, fn)
        rows[name] = {**st(b), "2015-20": st(b.loc[:"2020"])["sharpe"], "2021-26": st(b.loc["2021":])["sharpe"]}
    for k in M: rows[f"{k} alone"] = {**st(M[k]), "2015-20": st(M[k].loc[:"2020"])["sharpe"], "2021-26": st(M[k].loc["2021":])["sharpe"]}
    print(pd.DataFrame(rows).T.to_string())

    print("\n=== 2. Book-level sizing on the 3-sleeve book (inverse vol split)")
    b = book(M, invvol)
    vt, scl = overlay_vt(b)
    rows = {"no overlay": st(b), "vol target (trailing 12m)": st(vt), "drawdown halving": st(overlay_dd(b))}
    for k, v in list(rows.items()): rows[k] = {**v, "2015-20": None, "2021-26": None}
    rows["no overlay"].update({"2015-20": st(b.loc[:"2020"])["sharpe"], "2021-26": st(b.loc["2021":])["sharpe"]})
    rows["vol target (trailing 12m)"].update({"2015-20": st(vt.loc[:"2020"])["sharpe"], "2021-26": st(vt.loc["2021":])["sharpe"]})
    d = overlay_dd(b); rows["drawdown halving"].update({"2015-20": st(d.loc[:"2020"])["sharpe"], "2021-26": st(d.loc["2021":])["sharpe"]})
    print(pd.DataFrame(rows).T.to_string())

    print("\n=== 3. Same overlays on SPY simulated 2006-2026 (includes 2008), v4 rule")
    syn = L.syn; cst = 0.015 * prem_frac(P["atm"]).reindex(syn.index)
    sy, _, _, _ = v4(dict(short=syn - cst, long=-(syn + cst) - cst))
    ms = sy.groupby(sy.index.to_period("M")).sum() / 4
    vts, _ = overlay_vt(ms)
    print(pd.DataFrame({"no overlay": st(ms), "vol target": st(vts), "drawdown halving": st(overlay_dd(ms)),
                        "no overlay 2006-14": st(ms.loc[:"2014"]), "vol target 2006-14": st(vts.loc[:"2014"])}).T.to_string())
