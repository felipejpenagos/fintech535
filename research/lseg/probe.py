"""What option-implied history does LSEG have for SPY / S&P 500?
Prints only metadata (row counts, date ranges, column names), never values: the repo's logs are public."""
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

def meta(label, df):
    if df is None or len(df) == 0:
        print(f"{label}: empty"); return
    cols = [str(c) for c in df.columns][:12]
    nn = {c: int(df[c].notna().sum()) for c in df.columns[:12]}
    print(f"{label}: {len(df)} rows {str(df.index.min())[:10]} .. {str(df.index.max())[:10]} cols={cols} nonnull={nn}")

def summ(ric, start="1995-01-01", fields=None, interval=hp.Intervals.DAILY):
    try:
        kw = dict(universe=ric, start=start, end=today.isoformat(), interval=interval)
        if fields: kw["fields"] = fields
        return hp.summaries.Definition(**kw).get_data().data.df
    except Exception as e:
        print(f"{ric}: FAILED {type(e).__name__}: {str(e)[:120]}"); return None

print("== 1. volatility / correlation index RICs")
for r in [".VIX", ".VIX3M", ".VXV", ".VIX9D", ".VVIX", ".SKEW", ".COR1M", ".COR3M", ".COR9D", ".KCJ", ".ICJ", ".JCJ", ".VXD", ".VIX1D"]:
    meta(r, summ(r))

print("== 2. ATM implied-vol RICs")
for r in ["SPYATMIV.U", "SPY.ATMIV", ".SPXATMIV", "SPXATMIV.U", "SPXATMIV", "SPYIV.U", "SPY30IV.U"]:
    meta(r, summ(r, start="2005-01-01"))

print("== 3. discovery search")
for q in ["SPY at the money implied volatility", "S&P 500 implied volatility 30 day", "SPY implied volatility"]:
    try:
        df = ld.discovery.search(view=ld.discovery.Views.SEARCH_ALL, query=q, top=12, select="RIC,DocumentTitle")
        print(q, "->", [(r_.RIC, str(r_.DocumentTitle)[:50]) for r_ in df.itertuples()] if df is not None else None)
    except Exception as e:
        print(q, "FAILED", type(e).__name__)

print("== 4. TR fields")
for uni in ["SPY", ".SPX"]:
    for f in ["TR.30DayAtTheMoneyImpliedVolatilityIndexForCallOptions", "TR.30DayAtTheMoneyImpliedVolatilityIndexForPutOptions",
              "TR.ImpliedVolatility", "TR.ATMImpliedVolatility", "TR.30DATMIVCall", "TR.IVATM30"]:
        try:
            df = ld.get_history(universe=uni, fields=[f], start="2010-01-01", end=today.isoformat())
            meta(f"{uni} {f}", df)
        except Exception as e:
            print(f"{uni} {f}: FAILED {type(e).__name__}: {str(e)[:100]}")

print("== 5. expired SPY options: how far back do daily bars go?")
spy = summ("SPY", start="2008-01-01")
meta("SPY", spy)
close_col = next((c for c in ["TRDPRC_1", "CLOSE", "OFF_CLOSE"] if spy is not None and c in spy.columns), None)
def third_friday(y, m):
    d = dt.date(y, m, 15); return d + dt.timedelta(days=(4 - d.weekday()) % 7)
for (y, m) in [(2011, 3), (2013, 6), (2015, 3), (2017, 6), (2018, 3), (2019, 6), (2020, 3), (2021, 6), (2022, 3), (2023, 6), (2024, 3), (2025, 6), (2026, 3), (2026, 11)]:
    ex = third_friday(y, m)
    try:
        ref = spy[close_col].astype(float).loc[:str(ex - dt.timedelta(days=30))].dropna().iloc[-1]
    except Exception:
        print(ex, "no SPY ref"); continue
    K = float(round(ref))
    for cp in ("C", "P"):
        ric = build_ric("SPY", ex, K, cp, as_of=today)
        df = summ(ric, start=str(ex - dt.timedelta(days=45)), fields=["BID", "ASK", "TRDPRC_1"])
        if df is None or len(df) == 0:
            print(f"{ex} {cp} {ric}: empty"); continue
        nb = int(df["BID"].notna().sum()) if "BID" in df else -1
        nt = int(df["TRDPRC_1"].notna().sum()) if "TRDPRC_1" in df else -1
        print(f"{ex} {cp} {ric}: {len(df)} rows, bid {nb}, trade {nt}")
s.close()
