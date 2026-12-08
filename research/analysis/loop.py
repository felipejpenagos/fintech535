import pandas as pd, numpy as np
from disp import prem_frac
from book import piv
from protocol import at, stats
p = pd.read_pickle("panel.pkl"); lag = p.shift(1); med = lag["atm"].rolling(252, min_periods=120).median()
spx = p["spx"]; ma200 = spx.rolling(200).mean()
p["trend_up"] = (spx > ma200).astype(float); p["mom12"] = spx / spx.shift(252) - 1; p["mom1"] = spx / spx.shift(21) - 1
lag = p.shift(1)
syn = pd.read_pickle("synth_atm.pkl").dropna(); cst = 0.015 * prem_frac(p["atm"]).reindex(syn.index)
SYN = dict(short=syn - cst, long=-(syn + cst) - cst)
hb, ha = piv("legs_bid.pkl"), piv("legs_ask.pkl")
REAL = dict(short=(hb.atmC + hb.atmP).dropna()); REAL["long"] = -(ha.atmC + ha.atmP).reindex(REAL["short"].index)
def sig(name, idx): return lag[name].reindex(idx)
def book(B, sell_ok=None, buy_ok=None, size=True):
    s, l = B["short"], B["long"]; idx = s.index
    sw = ~(at("dep_pct", idx) > .8); sp = at("vix_off_peak", idx) > -0.001
    z = ((med / lag["atm"]) ** 2).clip(.25, 2).reindex(idx) if size else 1.0
    so = sw & ~sp if sell_ok is None else (sw & ~sp & sell_ok.reindex(idx).fillna(False).astype(bool))
    bo = sp if buy_ok is None else buy_ok.reindex(idx).fillna(False).astype(bool)
    return (s * z).where(so, 0.0) + l.fillna(0).where(bo, 0.0)
def row(name, x):
    m = x.groupby(x.index.to_period("M")).sum() / 4; es = m[m <= m.quantile(.05)].mean(); st = stats(x)
    return f"{name:46s} Sharpe {st['sharpe']:5.2f} ann {st['ann_ret']:5.2f}% maxdd {st['maxdd']:6.2f}% ES95 {es*1e4:5.0f}bp"
def both(name, sell_ok=None, buy_ok=None):
    sy = book(SYN, sell_ok, buy_ok); re = book(REAL, sell_ok, buy_ok)
    print(row(name + " | SIM 06-26", sy), f"| design {stats(sy.loc[:'2014'])['sharpe']:5.2f} test {stats(sy.loc['2015':])['sharpe']:5.2f}")
    print(row(" " * len(name) + " | REAL 15-26", re), f"| halves {stats(re.loc[:'2020'])['sharpe']:5.2f}/{stats(re.loc['2021':])['sharpe']:5.2f}")
    return sy, re
