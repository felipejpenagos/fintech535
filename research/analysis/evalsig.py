import numpy as np, pandas as pd
def nw(y, X, lags=4):
    y, X = np.asarray(y, float), np.asarray(X, float)
    XtX = np.linalg.inv(X.T @ X); b = XtX @ X.T @ y; u = (y - X @ b)[:, None] * X; S = u.T @ u
    for l in range(1, lags + 1):
        G = u[l:].T @ u[:-l]; S += (1 - l / (lags + 1)) * (G + G.T)
    return b, np.sqrt(np.diag(XtX @ S @ XtX))
SIG = ["dep_pct", "vrp_atm_trail", "vrp_har", "ts", "ts9", "vvix_pct", "cor_pct", "cor1m", "vix_pct", "vix_chg5", "vix_off_peak", "skew", "dd", "atm"]
def entry_frame(p, pnl):
    lag = p[SIG].shift(1)                                     # known before the entry close
    X = lag.reindex(pnl.index)
    return pd.concat([pnl.rename("pnl"), X], axis=1)
