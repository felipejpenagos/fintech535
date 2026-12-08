"""Dispersion research: 30-day ATM implied vol and daily closes for the largest S&P 500 stocks (about 2 requests each)."""
import datetime as dt, os, time, warnings
warnings.filterwarnings("ignore")
import pandas as pd
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
OUT = "research/data"; os.makedirs(OUT, exist_ok=True)
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)
today = dt.date.today()
def bars(ric, start, fields=None):
    for k in range(3):
        time.sleep(0.3)
        try:
            kw = dict(universe=ric, start=start, end=str(today), interval=hp.Intervals.DAILY)
            if fields: kw["fields"] = fields
            df = hp.summaries.Definition(**kw).get_data().data.df
            return None if df is None or df.empty else df.apply(pd.to_numeric, errors="coerce").astype("float64")
        except Exception as e:
            if "70005" in str(e): return None
            time.sleep(3 * (k + 1))
    return None
NAMES = {"AAPL": "AAPL.O", "MSFT": "MSFT.O", "NVDA": "NVDA.O", "AMZN": "AMZN.O", "GOOGL": "GOOGL.O", "META": "META.O", "AVGO": "AVGO.O",
         "TSLA": "TSLA.O", "BRKB": "BRKb.N", "JPM": "JPM.N", "LLY": "LLY.N", "V": "V.N", "XOM": "XOM.N", "UNH": "UNH.N", "MA": "MA.N",
         "JNJ": "JNJ.N", "PG": "PG.N", "HD": "HD.N", "COST": "COST.O", "WMT": "WMT.N", "NFLX": "NFLX.O", "ORCL": "ORCL.N", "BAC": "BAC.N", "KO": "KO.N"}
closes, ivs = {}, {}
for root, ric in NAMES.items():
    px = bars(ric, "2005-06-01", ["TRDPRC_1"])
    iv = bars(f"{root}ATMIV.U", "2006-01-01")
    if px is not None: closes[root] = px["TRDPRC_1"]
    if iv is not None and "30D_A_IM_C" in iv: ivs[root] = iv[["30D_A_IM_C", "30D_A_IM_P"]].mean(axis=1)
    print(f"{root}: closes {0 if px is None else len(px)}, ATM IV {0 if iv is None else len(iv)}", flush=True)
pd.DataFrame(closes).to_csv(f"{OUT}/disp_closes.csv"); pd.DataFrame(ivs).to_csv(f"{OUT}/disp_atmiv.csv")
s.close()
