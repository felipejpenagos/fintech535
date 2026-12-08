"""Second research pull: the same trade on other underlyings (QQQ, IWM, TLT, GLD).
Underlying closes, 30-day ATM implied vol, and Friday-entry one-month ATM straddles 2015-2026 (nearest listed strike
with entry-day quotes). Throttled to ~4 requests/second. Writes CSVs to research/data/ (encrypted before upload)."""
import datetime as dt, os, sys, time, threading, warnings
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
today = dt.date.today(); lock = threading.Lock(); last = [0.0]; N = [0]; ERR = {}
def bars(ric, start, end, fields=None, tries=4):
    for k in range(tries):
        with lock:                                                       # global pacing: <= ~4 requests per second
            wait = 0.25 - (time.time() - last[0])
            if wait > 0: time.sleep(wait)
            last[0] = time.time(); N[0] += 1
        try:
            kw = dict(universe=ric, start=str(start), end=str(end), interval=hp.Intervals.DAILY)
            if fields: kw["fields"] = fields
            df = hp.summaries.Definition(**kw).get_data().data.df
            if df is None or df.empty: return None
            df.index = pd.to_datetime(df.index).normalize()
            return df.apply(pd.to_numeric, errors="coerce").astype("float64")
        except Exception as e:
            m = str(e)
            if "70005" in m: return None
            ERR[type(e).__name__ + (" 429" if "429" in m else "")] = ERR.get(type(e).__name__ + (" 429" if "429" in m else ""), 0) + 1
            time.sleep(3 * (k + 1))
    return None
ROOTS = {"QQQ": "QQQ.O", "IWM": "IWM", "TLT": "TLT.O", "GLD": "GLD"}
for root, ric in ROOTS.items():
    px = None
    for r in (ric, root):
        px = bars(r, "2014-06-01", today, ["TRDPRC_1"])
        if px is not None: break
    iv = bars(f"{root}ATMIV.U", "2006-01-01", today)
    if px is None:
        print(root, "no underlying history"); continue
    px.to_csv(f"{OUT}/{root}.csv")
    if iv is not None: iv.to_csv(f"{OUT}/{root}ATMIV.csv")
    c = px["TRDPRC_1"].dropna()
    jobs = []
    for f in pd.date_range("2015-01-02", today - dt.timedelta(days=1), freq="W-FRI"):
        e = c.loc[:f].index
        if not len(e) or (f - e[-1]).days > 3: continue
        ex = (f + pd.Timedelta(days=28)).date()
        if ex >= today: continue
        jobs.append((e[-1], ex, float(c.loc[e[-1]])))
    def run(j):
        entry, ex, S = j
        k0 = round(S)
        for e_ in (ex, ex - dt.timedelta(days=1)):
            for K in sorted({k0 + d for d in (-2, -1, 0, 1, 2)}, key=lambda k: (abs(k - S), k)):
                got = []
                for cp in ("C", "P"):
                    df = bars(build_ric(root, e_, float(K), cp, as_of=today), entry.date(), e_, ["BID", "ASK"])
                    if df is None or entry not in df.index: break
                    df = df.copy(); df["cp"] = cp; df["K"] = K; df["entry"] = entry; df["expiry"] = e_; got.append(df)
                if len(got) == 2: return pd.concat(got)
                if not got and K == k0 and e_ == ex: continue
        return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        out = [d for d in pool.map(run, jobs) if d is not None]
    if out:
        o = pd.concat(out); o.index.name = "date"; o.to_csv(f"{OUT}/{root.lower()}_options.csv.gz")
    print(f"{root}: underlying {len(c)} days, ATM IV {'yes' if iv is not None else 'no'} ({0 if iv is None else len(iv)}), straddles {len(out)} of {len(jobs)}, requests so far {N[0]}, errors {ERR}", flush=True)
s.close()
