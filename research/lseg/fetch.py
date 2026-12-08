"""Pull the research dataset from LSEG. Writes CSVs to research/data/ (encrypted before upload; never committed).
Prints only counts."""
import datetime as dt, os, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
warnings.filterwarnings("ignore")
sys.path.insert(0, "hw5-final-cycle/src")
import pandas as pd
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
from rics import build_ric

OUT = "research/data"; os.makedirs(OUT, exist_ok=True)
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)
today = dt.date.today()

def bars(ric, start, end=None, fields=None, tries=3):
    for k in range(tries):
        try:
            kw = dict(universe=ric, start=str(start), end=str(end or today), interval=hp.Intervals.DAILY)
            if fields: kw["fields"] = fields
            df = hp.summaries.Definition(**kw).get_data().data.df
            return df
        except Exception as e:
            if "70005" in str(e) or "not found" in str(e).lower():
                return None
            time.sleep(2 * (k + 1))
    return None

# 1. index-level series
idx = {".VIX": "1995-01-01", ".VIX3M": "2007-01-01", ".VIX9D": "2011-01-01", ".VVIX": "2006-01-01",
       ".COR1M": "2006-01-01", ".COR3M": "2006-01-01", ".SPX": "1995-01-01", "SPY": "2005-01-01"}
for r, st in idx.items():
    df = bars(r, st)
    if df is not None:
        df.to_csv(f"{OUT}/{r.strip('.')}.csv"); print(r, len(df))
for r in ["SPXATMIV.U", "SPYATMIV.U"]:
    df = bars(r, "2006-01-01")
    if df is not None:
        df.to_csv(f"{OUT}/{r.split('.')[0]}.csv"); print(r, len(df))

# 2. expired SPY options: every Friday entry, expiry 4 weeks later; ATM call+put, 95/90 puts, 105/110 calls
spy = pd.read_csv(f"{OUT}/SPY.csv", index_col=0, parse_dates=True)
px = pd.to_numeric(spy["TRDPRC_1"], errors="coerce").dropna()
fridays = [d for d in pd.date_range("2015-01-02", today - dt.timedelta(days=1), freq="W-FRI")]
jobs = []
for f in fridays:
    if f not in px.index:
        prev = px.loc[:f].index
        if len(prev) == 0 or (f - prev[-1]).days > 3: continue
        entry = prev[-1]
    else:
        entry = f
    S = float(px.loc[entry]); ex = (f + pd.Timedelta(days=28)).date()
    if ex >= today: continue
    legs = [("C", round(S)), ("P", round(S)), ("P", round(S * .95)), ("P", round(S * .90)), ("C", round(S * 1.05)), ("C", round(S * 1.10))]
    for cp, K in legs:
        jobs.append((entry.date(), ex, cp, float(K)))
print("option jobs", len(jobs))

def run(j):
    entry, ex, cp, K = j
    for e in (ex, ex - dt.timedelta(days=1)):                 # holiday Friday -> Thursday expiry
        ric = build_ric("SPY", e, K, cp, as_of=today)
        df = bars(ric, entry, e, fields=["BID", "ASK", "TRDPRC_1"])
        if df is not None and len(df):
            df = df.copy(); df["ric"] = ric; df["entry"] = entry; df["expiry"] = e; df["cp"] = cp; df["K"] = K
            return df
    return None

t0 = time.time(); got = []
with ThreadPoolExecutor(max_workers=8) as pool:
    for i, df in enumerate(pool.map(run, jobs)):
        if df is not None: got.append(df)
        if i % 500 == 0: print(f"  {i}/{len(jobs)} done, {len(got)} with data, {time.time()-t0:.0f}s", flush=True)
opt = pd.concat(got); opt.index.name = "date"; opt.to_csv(f"{OUT}/spy_options.csv.gz")
print("options rows", len(opt), "contracts", opt["ric"].nunique(), "of", len(jobs))
s.close()
