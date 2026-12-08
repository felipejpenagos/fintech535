import pandas as pd, numpy as np
from structs import tag
from protocol import at, stats
p = pd.read_pickle("panel.pkl"); lag = p.shift(1); med = lag["atm"].rolling(252, min_periods=120).median()
spx_m = p["spx"].resample("ME").last().pct_change(); spx_m.index = spx_m.index.to_period("M")
def piv(name, col="pnl"):
    L = tag(pd.read_pickle(name)); w = L.pivot_table(index="entry", columns="leg", values=col, aggfunc="first")
    return w.div(L.groupby("entry")["S0"].first() * 100, axis=0)
def v3(sfile, lfile, size=None):
    hb, ha = piv(sfile), piv(lfile)
    s = (hb.atmC + hb.atmP).dropna(); l = -(ha.atmC + ha.atmP).reindex(s.index); idx = s.index
    sw = ~(at("dep_pct", idx) > .8); z = ((med / lag["atm"]) ** 2).clip(.25, 2).reindex(idx) if size is None else size.reindex(idx)
    sp = at("vix_off_peak", idx) > -0.001
    return (s * z).where(sw & ~sp, 0.0) + l.fillna(0).where(sp, 0.0), s, l
def report(name, x):
    st = stats(x); m = x.groupby(x.index.to_period("M")).sum() / 4
    q = m.quantile(.05); es = m[m <= q].mean()
    return dict(rule=name, sharpe=st["sharpe"], ann_ret=st["ann_ret"], vol=st["ann_vol"], maxdd=st["maxdd"], worst=st["worst_mo"],
                es95_bp=round(es * 1e4), corr_spx=round(m.corr(spx_m.reindex(m.index)), 2),
                h1=stats(x.loc[:"2020"])["sharpe"], h2=stats(x.loc["2021":])["sharpe"])
