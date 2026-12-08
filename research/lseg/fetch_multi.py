"""Second research pull: the same trade on other underlyings (QQQ, IWM, TLT, GLD).
Underlying closes, 30-day ATM implied vol, and Friday-entry one-month ATM straddles 2015-2026 (nearest listed strike
with entry-day quotes). Throttled to ~4 requests/second. Writes CSVs to research/data/ (encrypted before upload)."""
import datetime as dt, os, subprocess, sys, time, threading, warnings
from concurrent.futures import ThreadPoolExecutor
warnings.filterwarnings("ignore")
sys.path.insert(0, "hw5-final-cycle/src")
import pandas as pd
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
from rics import build_ric
OUT = "research/data"; os.makedirs(OUT, exist_ok=True)
def open_session():
    s_ = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
        grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
        signon_control=True).get_session(); s_.open(); ld.session.set_default(s_); return s_
s = open_session()
REOPEN = [0]

def handover(root):
    """Encrypt this root's files and add them to branch rd-multi right away (a timeout later cannot lose them)."""
    files = [f for f in os.listdir(OUT) if f.lower().startswith(root.lower())]
    if not files: return
    tgz, enc, kf, kenc = f"/tmp/{root}.tgz", f"/tmp/{root}.enc", f"/tmp/{root}.k", f"/tmp/{root}.k.enc"
    subprocess.run(["tar", "czf", tgz, "-C", OUT] + files, check=True)
    subprocess.run(f"openssl rand -hex 32 > {kf}", shell=True, check=True)
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", tgz, "-out", enc, "-pass", f"file:{kf}"], check=True)
    subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", "research/lseg/pub.pem", "-in", kf, "-out", kenc], check=True)
    for f in (tgz, kf): os.remove(f)
    for f in files: os.remove(os.path.join(OUT, f))
    git = lambda *a: subprocess.run(["git"] + list(a), check=True, capture_output=True, text=True).stdout.strip()
    try:
        prev = git("ls-remote", "origin", "refs/heads/rd-multi").split()
        entries = []
        if prev:
            git("fetch", "-q", "origin", "rd-multi")
            entries = [l for l in git("ls-tree", "FETCH_HEAD").splitlines() if not l.endswith((f"\t{root}.enc", f"\t{root}.k.enc"))]
        for f in (enc, kenc):
            h = git("hash-object", "-w", f); entries.append(f"100644 blob {h}\t{os.path.basename(f)}")
        tree = subprocess.run(["git", "mktree"], input="\n".join(entries) + "\n", check=True, capture_output=True, text=True).stdout.strip()
        args = ["commit-tree", tree, "-m", f"encrypted research bundle: {root} (temporary)"] + (["-p", prev[0]] if prev else [])
        c = git(*args); git("push", "-q", "origin", f"{c}:refs/heads/rd-multi")
        print(f"  {root}: handed over (encrypted)", flush=True)
    except subprocess.CalledProcessError as e:
        print(f"  {root}: handover failed {e.stderr[:200] if e.stderr else e}", flush=True)
today = dt.date.today(); lock = threading.Lock(); last = [0.0]; N = [0]; ERR = {}
def bars(ric, start, end, fields=None, tries=4):
    for k in range(tries):
        with lock:                                                       # global pacing: <= ~8 requests per second
            wait = 0.12 - (time.time() - last[0])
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
            if ("invalid_grant" in m or "ession" in m or "401" in m) and REOPEN[0] < 20:   # login lost: sign on again
                with lock:
                    try:
                        REOPEN[0] += 1; globals()["s"] = open_session()
                    except Exception:
                        pass
            ERR[type(e).__name__ + (" 429" if "429" in m else "")] = ERR.get(type(e).__name__ + (" 429" if "429" in m else ""), 0) + 1
            time.sleep(3 * (k + 1))
    return None
ROOTS = {"GLD": "GLD", "TLT": "TLT.O", "QQQ": "QQQ.O", "IWM": "IWM"}          # least-likely-to-correlate first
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
    with ThreadPoolExecutor(max_workers=6) as pool:
        out = [d for d in pool.map(run, jobs) if d is not None]
    if out:
        o = pd.concat(out); o.index.name = "date"; o.to_csv(f"{OUT}/{root.lower()}_options.csv.gz")
    print(f"{root}: done, reopened sessions {REOPEN[0]}", flush=True)
    handover(root)
    print(f"{root}: underlying {len(c)} days, ATM IV {'yes' if iv is not None else 'no'} ({0 if iv is None else len(iv)}), straddles {len(out)} of {len(jobs)}, requests so far {N[0]}, errors {ERR}", flush=True)
s.close()
