import os
import pandas as pd, numpy as np
D = os.environ.get("RESEARCH_DATA", "research/data/")   # decrypted LSEG + FRED pull, never committed
def px(name, col="TRDPRC_1"):
    d = pd.read_csv(D + name + ".csv", index_col=0, parse_dates=True)
    d.index = d.index.tz_localize(None).normalize() if d.index.tz is not None else d.index.normalize()
    return pd.to_numeric(d[col], errors="coerce").groupby(level=0).last()
def panel():
    p = pd.DataFrame({
        "vix": px("VIX"), "vix3m": px("VIX3M"), "vix9d": px("VIX9D"), "vvix": px("VVIX"),
        "cor1m": px("COR1M"), "cor3m": px("COR3M"), "spx": px("SPX"), "spy": px("SPY"),
        "spy_bid": px("SPY", "BID"), "spy_ask": px("SPY", "ASK"),
        "atm_c": px("SPXATMIV", "30D_A_IM_C"), "atm_p": px("SPXATMIV", "30D_A_IM_P"),
        "spyatm_c": px("SPYATMIV", "30D_A_IM_C"), "spyatm_p": px("SPYATMIV", "30D_A_IM_P"),
    })
    p = p[p["spx"].notna()]
    f = pd.read_csv(D + "fred.csv", index_col=0, parse_dates=True)
    p = p.join(f, how="left")
    p["atm"] = p[["atm_c", "atm_p"]].mean(axis=1)
    p["spyatm"] = p[["spyatm_c", "spyatm_p"]].mean(axis=1)
    return p
