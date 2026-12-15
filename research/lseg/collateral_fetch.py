"""CEE 491 collateral research (felipejpenagos/collateral-research): pull rate and futures series from LSEG.
Writes CSVs to research/data_collateral/ (encrypted before upload; never committed). Prints only counts."""
import os, time, warnings
warnings.filterwarnings("ignore")
import lseg.data as ld
from lseg.data.content import historical_pricing as hp

OUT = "research/data_collateral"; os.makedirs(OUT, exist_ok=True)
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)

def bars(ric, start, end="2026-12-14", tries=3):
    """Daily summaries in yearly chunks (the API caps rows per request)."""
    out = []
    for y in range(int(start[:4]), int(end[:4]) + 1):
        a, b = (start if y == int(start[:4]) else f"{y}-01-01"), (end if y == int(end[:4]) else f"{y}-12-31")
        for k in range(tries):
            try:
                df = hp.summaries.Definition(universe=ric, start=a, end=b, interval=hp.Intervals.DAILY).get_data().data.df
                if df is not None and len(df): out.append(df)
                break
            except Exception as e:
                if "70005" in str(e) or "not found" in str(e).lower():
                    return None
                time.sleep(2 * (k + 1))
    if not out:
        return None
    import pandas as pd
    return pd.concat(out)

RICS = {
    # bill and note benchmark yields (bid / ask / mid yield fields)
    "US1MT=RR": "2000-01-01", "US3MT=RR": "2000-01-01", "US6MT=RR": "2000-01-01", "US1YT=RR": "2000-01-01",
    "US2YT=RR": "2000-01-01",
    # overnight rates: SOFR, effective fed funds, IORB, general-collateral repo (candidates; missing ones print 'none')
    "USDSOFR=": "2018-04-01", "USONFFE=": "2000-01-01", "USIORB=": "2021-07-01", "USIOER=": "2008-10-01",
    "USGCREPO=": "2000-01-01", "USDGCON=": "2000-01-01", "USGCMR=": "2000-01-01",
    # continuation futures, for a 2000-2009 stress window (margins then modelled)
    "ESc1": "2000-01-01", "NQc1": "2000-01-01", "TYc1": "2000-01-01", "USc1": "2000-01-01",
    "CLc1": "2000-01-01", "GCc1": "2000-01-01", "URc1": "2000-01-01", "JYc1": "2000-01-01",
}
for ric, st in RICS.items():
    df = bars(ric, st)
    if df is None:
        print(ric, "none"); continue
    df.to_csv(f"{OUT}/{ric.replace('=', '_EQ').replace('.', '_')}.csv")
    print(ric, len(df), "rows,", len(df.columns), "fields")
s.close()
