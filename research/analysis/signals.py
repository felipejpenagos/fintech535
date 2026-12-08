import os
import sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "final-thesis", "src"))
import tracker as T
from load import panel

def har_forecast(rv2, min_train=500):
    """HAR-RV (Corsi 2009) on daily squared returns: forecast of the next-21-day variance, expanding window, no look-ahead.
    Regressors at t: mean r^2 over last 1, 5, 22 days. Target: mean r^2 over t+1..t+21 (known at t+21)."""
    d = pd.DataFrame({"d": rv2, "w": rv2.rolling(5).mean(), "m": rv2.rolling(22).mean()})
    y = rv2[::-1].rolling(21).mean()[::-1].shift(-1)
    X = np.column_stack([np.ones(len(d)), d.values]); f = np.full(len(d), np.nan)
    for t in range(min_train, len(d)):
        tr = slice(0, t - 21)                      # targets known by t
        Xt, yt = X[tr], y.values[tr]
        ok = np.isfinite(Xt).all(1) & np.isfinite(yt)
        if t % 21 == 0 or not 'beta' in dir():
            beta = np.linalg.lstsq(Xt[ok], yt[ok], rcond=None)[0]
        if np.isfinite(X[t]).all():
            f[t] = X[t] @ beta
    return pd.Series(f, index=d.index)

def build():
    p = panel()
    r = np.log(p["spx"]).diff()
    p["r"] = r
    p["rv_trail"] = np.sqrt(252 / 21 * (r ** 2).rolling(21).sum()) * 100
    p["rv_fwd"] = p["rv_trail"].shift(-21)
    p["har"] = np.sqrt(252 * har_forecast(r ** 2).clip(lower=0)) * 100      # forecast vol, %
    # macro correlation switch exactly as the tracker computes it (FRED panel, own-print diffs)
    f = p[[c for c in T.SERIES]].copy(); f.attrs["raw"] = p[T.SERIES]
    p["dep"] = T.dependence(f)
    p["dep_pct"] = p["dep"].rolling(252, min_periods=120).apply(T.pct_rank, raw=True)
    pr = lambda s, w=252: s.rolling(w, min_periods=120).apply(T.pct_rank, raw=True)
    p["vrp_atm_trail"] = p["atm"] - p["rv_trail"]
    p["vrp_har"] = (p["atm"] ** 2 - p["har"] ** 2) / p["atm"]                  # forecast variance premium, vol-point units
    p["ts"] = p["vix"] / p["vix3m"]                                            # >1: inverted term structure
    p["ts9"] = p["vix9d"] / p["vix"]
    p["vvix_pct"] = pr(p["vvix"]); p["cor_pct"] = pr(p["cor1m"]); p["vix_pct"] = pr(p["vix"])
    p["vix_chg5"] = p["vix"] / p["vix"].shift(5) - 1
    p["vix_off_peak"] = p["vix"] / p["vix"].rolling(21).max() - 1            # 0 at a fresh 1M high, negative after a spike
    p["skew"] = p["vix"] - p["atm"]                                            # VIX minus ATM: wing/skew premium proxy
    p["dd"] = p["spx"] / p["spx"].rolling(252).max() - 1
    # model P&L of a 21d ATM straddle sold at real ATM IV (per 1x notional): 1/2 * vega * (iv^2 - rv^2)/iv / S
    T_ = 21 / 252
    vega_frac = 2 * 0.3989 * np.sqrt(T_)                                       # straddle vega / S per 1.00 vol
    iv = p["atm"] / 100; rvf = p["rv_fwd"] / 100
    p["model_pnl"] = vega_frac * (iv ** 2 - rvf ** 2) / (2 * iv)
    return p
if __name__ == "__main__":
    p = build(); p.to_pickle("panel.pkl"); print(p[["har","dep_pct","ts","vrp_har","model_pnl"]].describe().round(3).to_string())
