"""Design on 2006-2014 (synthetic ATM-IV hedge), test once on 2015-2026 with real SPY option quotes."""
import numpy as np, pandas as pd, warnings
warnings.filterwarnings("ignore")
from evalsig import SIG, entry_frame
from structs import build
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer

p = pd.read_pickle("panel.pkl"); syn = pd.read_pickle("synth_atm.pkl")
Rm, _, _ = build(pd.read_pickle("legs_mid.pkl")); Rb, _, _ = build(pd.read_pickle("legs_bid.pkl"))
real_mid, real_bid = Rm["ATM straddle (hedged)"].dropna(), Rb["ATM straddle (hedged)"].dropna()
F = entry_frame(p, syn)
lagp = p.shift(1)
def at(col, idx): return lagp[col].reindex(idx)

def rules(idx):
    dep, ts, off, iv = at("dep_pct", idx), at("ts", idx), at("vix_off_peak", idx), at("atm", idx)
    r = {}
    r["always"] = pd.Series(True, index=idx)
    r["thesis switch (corr pct <= 80%)"] = ~(dep > .8)
    r["curve not inverted (VIX < VIX3M)"] = ~(ts > 1)
    r["VIX not at a fresh 1M high"] = ~(off > -0.001)
    r["stress-off: any of the three"] = r["thesis switch (corr pct <= 80%)"] & r["curve not inverted (VIX < VIX3M)"] & r["VIX not at a fresh 1M high"]
    return r

def ml_preds(idx_test):
    """Walk-forward: train on synthetic entries ending 5 weeks before each refit date, refit every 13 weeks."""
    X_all, y_all = F[SIG], F["pnl"]
    models = {"ridge": lambda: make_pipeline(SimpleImputer(), StandardScaler(), Ridge(alpha=50.0)),
              "logit": lambda: make_pipeline(SimpleImputer(), StandardScaler(), LogisticRegression(C=0.1)),
              "gbm": lambda: make_pipeline(SimpleImputer(), HistGradientBoostingRegressor(max_depth=2, max_iter=150, learning_rate=0.05, min_samples_leaf=40))}
    out = {k: pd.Series(np.nan, index=idx_test) for k in models}
    refits = idx_test[::13]
    for i, t0 in enumerate(refits):
        t1 = refits[i + 1] if i + 1 < len(refits) else idx_test[-1] + pd.Timedelta(days=1)
        tr = y_all.index < t0 - pd.Timedelta(days=35)
        Xtr, ytr = X_all[tr], y_all[tr]
        Xte = lagp[SIG].reindex(idx_test[(idx_test >= t0) & (idx_test < t1)])
        for k, mk in models.items():
            m = mk()
            if k == "logit":
                m.fit(Xtr, (ytr > 0).astype(int)); pr = m.predict_proba(Xte)[:, 1] - (ytr > 0).mean()
            else:
                m.fit(Xtr, ytr); pr = m.predict(Xte)
            out[k].loc[Xte.index] = pr
    return out

def stats(x):
    x = x.dropna(); m = x.groupby(x.index.to_period("M")).sum() / 4
    eq = m.cumsum()
    return dict(entries=int((x != 0).sum()), ann_ret=round(m.mean() * 12 * 100, 2), ann_vol=round(m.std() * np.sqrt(12) * 100, 2),
                sharpe=round(m.mean() / m.std() * np.sqrt(12), 2), worst_mo=round(m.min() * 100, 2), maxdd=round((eq - eq.cummax()).min() * 100, 2))

def table(pnl, idx_filter=None, extra=None):
    idx = pnl.index
    rs = rules(idx); rs.update(extra or {})
    return pd.DataFrame({k: stats(pnl.where(v.reindex(idx).fillna(False).astype(bool), 0.0)) for k, v in rs.items()}).T

if __name__ == "__main__":
    design = syn[syn.index < "2015-01-01"]
    print("=== DESIGN 2006-2014, synthetic (ann. % of notional, ~1 straddle open)"); print(table(design).to_string())
    ml_mid = ml_preds(real_mid.index)
    ml_rules = {f"ML {k} (take if pred > 0)": (v > 0) for k, v in ml_mid.items()}
    for name, s in [("REAL quotes, sold at mid", real_mid), ("REAL quotes, sold at bid", real_bid), ("synthetic", syn[syn.index >= "2015-01-01"])]:
        ext = {k: v.reindex(s.index) for k, v in ml_rules.items()}
        print(f"\n=== TEST 2015-2026, {name}"); print(table(s, extra=ext).to_string())
    pd.to_pickle(dict(ml=ml_mid), "ml_preds.pkl")
