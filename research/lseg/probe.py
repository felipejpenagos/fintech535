"""Probe: why the 9 Dec 2026 live entry did not replay. Metadata only (row counts, dates, strikes)."""
import datetime as dt, os, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, "hw5-final-cycle/src")
import pandas as pd
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
from rics import build_ric
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)
today = dt.date.today()
def get(ric, start, end, fields):
    try:
        df = hp.summaries.Definition(universe=ric, start=str(start), end=str(end), interval=hp.Intervals.DAILY, fields=fields).get_data().data.df
        return df
    except Exception as e:
        return "NOT FOUND" if "70005" in str(e) else f"ERR {str(e)[:120]}"
for und, root in [("SPY", "SPY"), ("IWM", "IWM")]:
    px = get(und, dt.date(2026, 12, 1), today, ["TRDPRC_1"])
    print(und, "closes dates:", [str(i)[:10] for i in px.index][-4:] if not isinstance(px, str) else px)
    S9 = float(pd.to_numeric(px["TRDPRC_1"]).iloc[-1]) if not isinstance(px, str) else None   # last close = 9 Dec
    print(und, "has a 9 Dec close:", S9 is not None)
    for ex in (dt.date(2027, 1, 8), dt.date(2027, 1, 15), dt.date(2027, 1, 7)):
        for K in sorted({round(S9) + d for d in (-2, -1, 0, 1, 2)}):
            r = build_ric(root, ex, float(K), "C", as_of=today)
            df = get(r, dt.date(2026, 12, 8), today, ["BID", "ASK"])
            print(f"  {r:20s}", df if isinstance(df, str) else f"{len(df)} rows, dates {[str(i)[:10] for i in df.index]}")
s.close()
