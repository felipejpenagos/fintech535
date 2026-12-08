"""Probe: is LSEG refusing because of a request quota, or because of our RICs? Metadata only."""
import datetime as dt, os, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, "hw5-final-cycle/src")
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
from rics import build_ric
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)
today = dt.date.today()
def n(ric, start, end, fields=("BID", "ASK")):
    try:
        df = hp.summaries.Definition(universe=ric, start=str(start), end=str(end), interval=hp.Intervals.DAILY, fields=list(fields)).get_data().data.df
        return f"{len(df)} rows" if df is not None else "none"
    except Exception as e:
        m = str(e); return "NOT FOUND (70005)" if "70005" in m else f"ERR {type(e).__name__} {'429' if '429' in m else ''} {m[:90]}"
D = dt.date
print("A. known-good expired Friday contract from the research pull:", n("SPYK202676000.U^K26", D(2026, 10, 23), D(2026, 11, 20)))
print("B. SPY itself:", n("SPY", D(2026, 11, 20), today, ("TRDPRC_1",)))
spy_k = 685.0
for label, ex in [("live Fri 11 Dec", D(2026, 12, 11)), ("live Fri 18 Dec (monthly)", D(2026, 12, 18)), ("live Tue 15 Dec", D(2026, 12, 15)),
                  ("live Wed 16 Dec", D(2026, 12, 16)), ("live Fri 8 Jan", D(2027, 1, 8)), ("live Tue 5 Jan", D(2027, 1, 5))]:
    for K in (spy_k - 10, spy_k, spy_k + 10):
        ric = build_ric("SPY", ex, K, "C", as_of=today)
        print(f"C. {label:26s} {ric:22s}", n(ric, today - dt.timedelta(days=10), today))
for label, ex, K in [("expired Tue 1 Jul 2025", D(2025, 7, 1), 610.0), ("expired Wed 2 Jul 2025", D(2025, 7, 2), 610.0),
                     ("expired Mon 30 Jun 2025", D(2025, 6, 30), 610.0), ("expired Thu 6 Nov 2025", D(2025, 11, 6), 680.0),
                     ("expired Tue 25 Nov 2025", D(2025, 11, 25), 670.0), ("expired Fri 28 Nov 2025", D(2025, 11, 28), 670.0)]:
    ric = build_ric("SPY", ex, K, "C", as_of=today)
    print(f"D. {label:26s} {ric:22s}", n(ric, ex - dt.timedelta(days=30), ex))
s.close()
