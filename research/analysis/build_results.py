import os
"""Derived research results for the thesis page (no raw LSEG data: averages, test statistics, P&L curves)."""
import json, math, numpy as np, pandas as pd, warnings
warnings.filterwarnings("ignore")
from statistics import NormalDist
from structs import build, tag
from evalsig import SIG, entry_frame, nw
from protocol import rules, stats, at, syn, real_mid, real_bid, ml_preds, table
p = pd.read_pickle("panel.pkl"); lag = p.shift(1)
Rb, _, _ = build(pd.read_pickle("legs_bid.pkl")); Rm, _, _ = build(pd.read_pickle("legs_mid.pkl"))
med = lag["atm"].rolling(252, min_periods=120).median()
size = lambda idx: ((med / lag["atm"]) ** 2).clip(.25, 2).reindex(idx)
out = {}
# 1 VIX vs ATM gap
x = p.dropna(subset=["vix", "atm"]); g = x["vix"] - x["atm"]
out["gap"] = dict(mean=round(g.mean(), 2), median=round(g.median(), 2), p10=round(g.quantile(.1), 2), p90=round(g.quantile(.9), 2),
                  by_year={str(k): round(v, 2) for k, v in g.groupby(g.index.year).mean().items()})
y = pd.DataFrame({"vix": p["vix"], "atm": p["atm"], "rv": p["rv_fwd"]}).dropna()
out["premium_def"] = dict(vix_minus_rv=round((y.vix - y.rv).mean(), 2), atm_minus_rv=round((y.atm - y.rv).mean(), 2),
                          vix_pos=round(((y.vix - y.rv) > 0).mean(), 3), atm_pos=round(((y.atm - y.rv) > 0).mean(), 3))
# 2 where the premium lives (real quotes)
L = tag(pd.read_pickle("legs_mid.pkl")); L["ivrv"] = (L.iv0 - L.rv) * 100; L["sp"] = L.spread / L.prem * 100
names = {"p90": "90% put", "p95": "95% put", "atmP": "ATM put", "atmC": "ATM call", "c105": "105% call", "c110": "110% call"}
out["legs"] = [dict(leg=names[k], iv=round(r.iv0 * 100, 1), rv=round(r.rv * 100, 1), ivrv=round(r.ivrv, 1), spread_pct=round(r.sp, 1), n=int(r.n))
               for k, r in L.groupby("leg").agg(iv0=("iv0", "mean"), rv=("rv", "mean"), ivrv=("ivrv", "mean"), sp=("sp", "mean"), n=("iv0", "size")).loc[list(names)].iterrows()]
# 3 model validation
from synth import run as _run
sy = pd.read_pickle("synth_atm.pkl"); real = Rm["ATM straddle (hedged)"].dropna()
j = pd.concat([real.rename("real"), sy.rename("syn"), p["model_pnl"].reindex(real.index).rename("formula")], axis=1).dropna()
out["validation"] = dict(n=len(j), corr_formula=round(j.real.corr(j.formula), 2), corr_sim=round(j.real.corr(j.syn), 3),
                         mean_real_bp=round(j.real.mean() * 1e4, 1), mean_formula_bp=round(j.formula.mean() * 1e4, 1), mean_sim_bp=round(j.syn.mean() * 1e4, 1),
                         slope_sim=round(float(np.polyfit(j.syn, j.real, 1)[0]), 2))
# 4 signals, 2006-2026 simulated
F = entry_frame(p, sy); labels = {"vix_off_peak": "VIX vs its 1-month high", "ts": "VIX / VIX3M (term structure)", "dep_pct": "Cross-asset correlation pct (the switch)",
     "vix_chg5": "VIX change over 5 days", "vix_pct": "VIX percentile", "ts9": "VIX9D / VIX", "vrp_atm_trail": "ATM vol minus trailing realized",
     "atm": "ATM vol level", "vrp_har": "ATM vol minus HAR forecast", "vvix_pct": "VVIX percentile", "cor_pct": "Implied correlation pct (COR1M)",
     "dd": "S&P drawdown", "skew": "VIX minus ATM vol (skew)", "cor1m": "Implied correlation level (COR1M)"}
sig = []
for s_ in SIG:
    d = F[["pnl", s_]].dropna(); z = (d[s_] - d[s_].mean()) / d[s_].std()
    b, se = nw(d.pnl * 1e4, np.column_stack([np.ones(len(d)), z])); q = pd.qcut(d[s_], 5, labels=False, duplicates="drop")
    sig.append(dict(signal=labels[s_], t=round(b[1] / se[1], 2), beta=round(b[1], 1), q=[round(v * 1e4, 1) for v in d.pnl.groupby(q).mean()]))
out["signals"] = sorted(sig, key=lambda r: r["t"])
# 5 protocol tables
def tab(df): return [dict(rule=k, **{kk: (None if pd.isna(vv) else float(vv)) for kk, vv in r.items()}) for k, r in df.iterrows()]
out["design"] = tab(table(syn[syn.index < "2015-01-01"]))
mlp = ml_preds(real_bid.index); mlr = {f"ML {k}": (v > 0) for k, v in mlp.items()}
out["test_bid"] = tab(table(real_bid, extra=mlr)); out["test_mid"] = tab(table(real_mid, extra={k: v.reindex(real_mid.index) for k, v in mlr.items()}))
# 6 structures
st = []
for k in Rb:
    s_ = Rb[k].dropna(); sw = ~(at("dep_pct", s_.index) > .8); a, b_ = stats(s_), stats(s_.where(sw, 0.0))
    st.append(dict(structure=k, always_sharpe=a["sharpe"], always_ret=a["ann_ret"], always_dd=a["maxdd"], switch_sharpe=b_["sharpe"], switch_ret=b_["ann_ret"], switch_dd=b_["maxdd"]))
out["structures"] = st
# 7 sizing and the final rule
fin = {}
for name, s_ in [("ATM straddle, real quotes at bid 2015-26", real_bid), ("ATM straddle, simulated 2006-26", syn), ("95/105 strangle, real quotes at bid 2015-26", Rb["95/105 strangle (hedged)"].dropna())]:
    sw = ~(at("dep_pct", s_.index) > .8); z = size(s_.index)
    fin[name] = {"always": stats(s_), "switch": stats(s_.where(sw, 0.0)), "switch + sizing": stats((s_ * z).where(sw, 0.0))}
out["final"] = fin
def curve(s_):
    m = s_.groupby(s_.index.to_period("M")).sum() / 4; return [str(i) for i in m.index], [round(v * 100, 3) for v in m.cumsum()]
sw = ~(at("dep_pct", real_bid.index) > .8); z = size(real_bid.index)
mo, a_ = curve(real_bid); _, b_ = curve(real_bid.where(sw, 0.0)); _, c_ = curve((real_bid * z).where(sw, 0.0))
out["curve_real"] = dict(months=mo, always=a_, switch=b_, sized=c_)
sw2 = ~(at("dep_pct", syn.index) > .8); z2 = size(syn.index)
mo2, a2 = curve(syn); _, b2 = curve(syn.where(sw2, 0.0)); _, c2 = curve((syn * z2).where(sw2, 0.0))
out["curve_syn"] = dict(months=mo2, always=a2, switch=b2, sized=c2)
# 8 bootstrap and deflated Sharpe (recomputed numbers from the research log)
def boot(pnl, take, B=4000, blk=3, seed=1):
    ma = pnl.groupby(pnl.index.to_period("M")).sum() / 4; ms = pnl.where(take, 0.0).groupby(pnl.index.to_period("M")).sum() / 4
    jj = pd.concat([ma, ms], axis=1).dropna().values; n = len(jj); rng = np.random.default_rng(seed); d = []
    for _ in range(B):
        stt = rng.integers(0, n - blk, size=n // blk + 1); ix = np.concatenate([np.arange(s0, s0 + blk) for s0 in stt])[:n]; xx = jj[ix]
        d.append(xx[:, 1].mean() / xx[:, 1].std() * math.sqrt(12) - xx[:, 0].mean() / xx[:, 0].std() * math.sqrt(12))
    d = np.array(d); return dict(gain=round(ms.mean() / ms.std() * math.sqrt(12) - ma.mean() / ma.std() * math.sqrt(12), 2), p=round(float((d <= 0).mean()), 3),
                                 lo=round(float(np.quantile(d, .05)), 2), hi=round(float(np.quantile(d, .95)), 2))
out["bootstrap"] = {"real quotes 2015-26 (bid)": boot(real_bid, ~(at("dep_pct", real_bid.index) > .8)), "simulated 2006-26": boot(syn, ~(at("dep_pct", syn.index) > .8))}
out["dsr"] = dict(trials=138, best="95/105 strangle + switch + sizing", best_sharpe=0.84, null_max_sharpe=0.59, dsr=0.72,
                  halves={"ATM straddle + switch": [0.40, 0.44], "ATM straddle + switch + sizing": [0.42, 0.76], "95/105 strangle + switch + sizing": [0.24, 2.07]})
# 9 implied vs realized correlation 2x2 (exploratory)
d = pd.DataFrame({"pnl": syn, "dep": lag["dep_pct"].reindex(syn.index), "cor": lag["cor_pct"].reindex(syn.index)}).dropna()
out["corr2x2"] = {f"{'high' if h else 'normal'}|{'priced high' if c else 'priced low'}": dict(bp=round(g_.pnl.mean() * 1e4, 1), n=len(g_))
                  for (h, c), g_ in d.groupby([d.dep > .8, d.cor > .5])}
# 10 calibration of wrong-if tests and the Oct-Nov 2026 episode
s_ = real_bid
out["calibration"] = dict(mean6m_neg=round(float((s_.rolling(26).mean().dropna() < 0).mean()), 2), mean3y_neg=round(float((s_.rolling(156).mean().dropna() < 0).mean()), 2))
r26 = s_.loc["2026-01-01":]; out["y2026"] = {str(k): round(v * 1e4, 0) for k, v in r26.groupby(r26.index.month).mean().items()}
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "final-thesis", "research.json"), "w"), separators=(",", ":"), default=float)
print("written", list(out))
