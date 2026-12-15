"""
tracker.py -- nightly tracker for the thesis "SPX options overprice index variance,
except right after Fed surprises, when cross-asset correlation jumps."

    python3 final-thesis/src/tracker.py            # fetches FRED, writes final-thesis/tracker.json

Data (all public, FRED, daily):
    VIXCLS        30-day implied vol of the S&P 500 (CBOE VIX)
    SP500         S&P 500 index level
    DGS2, DGS10   2- and 10-year Treasury yields
    BAMLC0A0CM    investment-grade corporate spread
    BAMLH0A0HYM2  high-yield corporate spread
    DTWEXBGS      broad trade-weighted dollar
    DCOILWTICO    WTI crude oil

What it computes (one row per S&P trading day):
    rv_trail   realized vol over the last 21 days       sqrt(252/21 * sum r^2), in vol points
    rv_fwd     realized vol over the NEXT 21 days       (known only 21 days later)
    vrp        VIX - rv_fwd: the premium a seller actually earned
    dep        cross-asset dependence: 20-day average |correlation| of daily changes in
               2y, 10y, IG, HY, log dollar, log oil (the independent study's panel, VIX left
               out so the switch does not reuse the thing it is timing)
    surprise   Fed decision days where the 2-year yield moved >= 10 bp close to close
    switch     the strategy's rule: OFF when dep is above its 80th percentile of the
               past year (trailing, no look-ahead); ON otherwise
    fed_on     the first switch tested (OFF after a Fed surprise until dep settles);
               kept for comparison because it did not work
    pnl        delta-hedged short 21-day ATM SPY straddle, one per day (a 21-rung ladder):
               P&L ~ vega * (iv^2 - rv^2) / (2 iv), iv = VIX - haircut, net of costs
"""
import io
import json
import math
import sys
import urllib.request
from statistics import NormalDist
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "tracker.json"
START = "2016-01-01"
SERIES = ["VIXCLS", "SP500", "DGS2", "DGS10", "BAMLC0A0CM", "BAMLH0A0HYM2", "DTWEXBGS", "DCOILWTICO"]

N = 21                 # option life and realized-vol window (trading days)
DEP_WIN = 20           # correlation window
DEP_PCT_OFF = 0.80     # switch OFF above this percentile of the past year's dependence (set once, not tuned)
SURPRISE_BP = 10       # |change in 2y yield| on decision day that counts as a surprise
OFF_MIN, OFF_MAX = 5, 20
IV_HAIRCUT = 2.0       # VIX sits ~1-3 vol points above 30-day ATM implied vol (it includes OTM puts)
COST = 15.0            # $ per straddle per month: entry half-spread on 2 legs + daily hedge trades
SPY_PER_SPX = 0.1      # SPY ~ S&P 500 / 10
INCEPTION = "2026-12-02"   # thesis published 3 Dec 2026; live record counts from the 2 Dec close
LIVE_VERSION = 2           # bump only to re-baseline the live record; otherwise past rows are frozen
MACRO = ["DGS2", "DGS10", "BAMLC0A0CM", "BAMLH0A0HYM2", "DTWEXBGS", "DCOILWTICO"]

# FOMC decision days (second day of each meeting), federalreserve.gov calendar
FOMC = """2016-01-27 2016-03-16 2016-04-27 2016-06-15 2016-07-27 2016-09-21 2016-11-02 2016-12-14
2017-02-01 2017-03-15 2017-05-03 2017-06-14 2017-07-26 2017-09-20 2017-11-01 2017-12-13
2018-01-31 2018-03-21 2018-05-02 2018-06-13 2018-08-01 2018-09-26 2018-11-08 2018-12-19
2019-01-30 2019-03-20 2019-05-01 2019-06-19 2019-07-31 2019-09-18 2019-10-30 2019-12-11
2020-01-29 2020-03-03 2020-03-15 2020-04-29 2020-06-10 2020-07-29 2020-09-16 2020-11-05 2020-12-16
2021-01-27 2021-03-17 2021-04-28 2021-06-16 2021-07-28 2021-09-22 2021-11-03 2021-12-15
2022-01-26 2022-03-16 2022-05-04 2022-06-15 2022-07-27 2022-09-21 2022-11-02 2022-12-14
2023-02-01 2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13
2024-01-31 2024-03-20 2024-05-01 2024-06-12 2024-07-31 2024-09-18 2024-11-07 2024-12-18
2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10
2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09
2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15 2027-11-17""".split()  # 2027: Fed schedule revised 12 Nov 2026 (26-27 Oct is a strategy meeting, no decision)


# ---------------------------------------------------------------- data

UA = {"User-Agent": "Mozilla/5.0 (fintech535 thesis tracker; github.com/felipejpenagos/fintech535)"}
BACKUP = {   # public mirrors for the two series the thesis cannot run without; tried in order
    "VIXCLS": ["https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"],
    "SP500": ["https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=2y&interval=1d",
              "https://cdn.cboe.com/api/global/us_indices/daily_prices/SPX_History.csv",
              "https://stooq.com/q/d/l/?s=^spx&i=d"],
}


def backup(sid):
    """First mirror that answers with a date and a close column, as a clean Series named sid."""
    for url in BACKUP[sid]:
        try:
            if "yahoo" in url:                              # JSON chart API: unix timestamps and closes
                r = json.loads(get(url, tries=2, timeout=30))["chart"]["result"][0]
                idx = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None).normalize()
                out = pd.Series(r["indicators"]["quote"][0]["close"], index=idx, name=sid, dtype=float).dropna()
                out = out[~out.index.duplicated(keep="last")].sort_index()
                now_et = pd.Timestamp.now(tz="America/New_York")
                if now_et.hour * 60 + now_et.minute < 16 * 60 + 30:      # today's bar is still trading: not a close yet
                    out = out[out.index < now_et.tz_localize(None).normalize()]
                if len(out):
                    return out, url.split("/")[2]
                continue
            b = pd.read_csv(io.StringIO(get(url, tries=2, timeout=30)))
            cols = {c.strip().lower(): c for c in b.columns}
            dc, vc = cols.get("date"), cols.get("close") or cols.get(sid.lower())
            if not dc or not vc:
                continue
            out = pd.Series(pd.to_numeric(b[vc], errors="coerce").values,
                            index=pd.to_datetime(b[dc]), name=sid).dropna().sort_index()
            if len(out):
                return out, url.split("/")[2]
        except Exception:
            continue
    raise RuntimeError(f"no backup answered for {sid}")


def get(url, tries=4, timeout=90):
    import time
    last = None
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode()
        except Exception as e:                               # FRED throttles cloud runners now and then
            last = e
            print(f"  retry {k + 1}/{tries} {url.split('?')[0][-40:]}: {type(e).__name__}", file=sys.stderr)
            time.sleep(5 * (k + 1))
    raise last


def fetch(sid):
    try:
        raw = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={START}")
        df = pd.read_csv(io.StringIO(raw))
        df.columns = ["date", sid]
        src = "FRED"
    except Exception:
        if sid not in BACKUP:
            raise
        b_, src = backup(sid)
        df = b_.rename_axis("date").reset_index()
    df["date"] = pd.to_datetime(df["date"])
    df[sid] = pd.to_numeric(df[sid], errors="coerce")      # FRED marks gaps with "."
    s = df.set_index("date")[sid]
    s = s[s.index >= START]
    if src == "FRED" and sid in BACKUP:                     # FRED's S&P 500 can lag a few days: top up the tail
        try:
            b_, host = backup(sid)
            new = b_[b_.index > s.dropna().index[-1]]
            if len(new):
                s = pd.concat([s, new]).rename(sid)
                src = f"FRED + {len(new)} newer days from {host}"
        except Exception as e:
            print(f"  {sid}: backup top-up skipped ({type(e).__name__})", file=sys.stderr)
    print(f"  {sid}: {s.notna().sum()} days from {src}, last {s.dropna().index[-1].date()}", file=sys.stderr)
    SOURCES[sid] = src
    return s


SOURCES = {}


def load(fetcher=fetch):
    raw = pd.concat([fetcher(s) for s in SERIES], axis=1, sort=True)
    days = raw["SP500"].dropna().index                       # S&P trading calendar
    d = raw.reindex(raw.index.union(days)).ffill(limit=3).reindex(days)
    d.attrs["raw"] = raw                                      # un-filled data: the correlation index and live rows use it
    return d


# ---------------------------------------------------------------- calculations

def realized(r, n=N):
    return np.sqrt(252 / n * (r ** 2).rolling(n).sum()) * 100


def dependence(d, win=DEP_WIN):
    """Correlation index on the dates each market actually printed, then carried onto the S&P calendar.

    Changes are taken on each series' own observations, so a series FRED has not posted yet (oil runs
    a few days behind) or a bond-market holiday never shows up as a fake zero change. A day's value
    uses data through that day only; the S&P calendar gets the latest value known (no look-ahead)."""
    raw = d.attrs.get("raw", d)
    tf = {"DGS2": "diff", "DGS10": "diff", "BAMLC0A0CM": "diff", "BAMLH0A0HYM2": "diff",
          "DTWEXBGS": "logdiff", "DCOILWTICO": "logdiff"}
    cols = {}
    for c, how in tf.items():
        v = raw[c].dropna()
        cols[c] = v.diff() if how == "diff" else np.log(v.where(v > 0)).diff()
    x = pd.DataFrame(cols).sort_index()
    x = x[x.notna().sum(axis=1) >= 4]                         # a day counts once most of the panel printed
    obs = pd.Series(np.nan, index=x.index)
    vals = x.values
    for i in range(win, len(x)):
        w = vals[i - win + 1:i + 1]
        keep = [j for j in range(w.shape[1]) if np.isfinite(w[:, j]).sum() >= win - 3]   # spreads start in 2023
        if len(keep) < 4:
            continue
        w = w[:, keep]
        w = w[np.isfinite(w).all(axis=1)]
        if len(w) < win - 3:
            continue
        c = np.corrcoef(w, rowvar=False)
        k = len(keep)
        obs.iloc[i] = (np.abs(c).sum() - k) / (k * (k - 1))
    return obs.reindex(obs.index.union(d.index)).ffill(limit=5).reindex(d.index)


def pct_rank(w):
    """Percentile of the last value against the previous ones in the window, ignoring gaps."""
    if np.isnan(w[-1]):
        return np.nan
    past = w[:-1][np.isfinite(w[:-1])]
    return (past <= w[-1]).mean() if len(past) else np.nan


def fed_events(d):
    days = d.index
    ev = []
    for s in FOMC:
        t = pd.Timestamp(s)
        if t not in days or days.get_loc(t) == 0:
            continue
        i = days.get_loc(t)
        move = (d["DGS2"].iloc[i] - d["DGS2"].iloc[i - 1]) * 100
        ev.append(dict(date=s, i=i, move_bp=None if np.isnan(move) else round(float(move), 1),
                       surprise=bool(not np.isnan(move) and abs(move) >= SURPRISE_BP)))
    return ev


def switch(d, ev):
    on = pd.Series(True, index=d.index)
    dep = d["dep"].values
    for e in ev:
        if not e["surprise"]:
            continue
        i, pre = e["i"], dep[e["i"] - 1]
        for k in range(1, OFF_MAX + 1):
            j = i + k
            if j >= len(on):
                break
            if k > OFF_MIN and not np.isnan(pre) and not np.isnan(dep[j - 1]) and dep[j - 1] <= pre:
                break
            on.iloc[j] = False
    return on


def straddle_pnl(d, haircut=IV_HAIRCUT):
    """Per-straddle P&L, entered at each close, held 21 days, delta-hedged daily."""
    S = d["SP500"] * SPY_PER_SPX
    iv = (d["VIXCLS"] - haircut).clip(lower=5) / 100
    rv = d["rv_fwd"] / 100
    T = N / 252
    vega = 2 * S * math.sqrt(T) * 0.3989 * 100                # $ per 1.00 vol, 100 shares, 2 legs
    gross = vega * (iv ** 2 - rv ** 2) / (2 * iv)
    return gross, gross - COST


def perf(monthly):
    m = monthly.dropna()
    if len(m) < 6:
        return {}
    eq = m.cumsum()
    return dict(months=int(len(m)), mean=round(float(m.mean()), 1), stdev=round(float(m.std()), 1),
                sharpe=round(float(m.mean() / m.std() * math.sqrt(12)), 2) if m.std() > 0 else None,
                hit=round(float((m > 0).mean()), 3), worst=round(float(m.min()), 1),
                max_dd=round(float((eq - eq.cummax()).min()), 1), total=round(float(m.sum()), 1))


def build(d):
    r = np.log(d["SP500"]).diff()
    d["rv_trail"] = realized(r)
    d["rv_fwd"] = realized(r).shift(-N)
    d["vrp"] = d["VIXCLS"] - d["rv_fwd"]
    d["vrp_trail"] = d["VIXCLS"] - d["rv_trail"]
    d["dep"] = dependence(d)
    d["dep_pct"] = d["dep"].rolling(252, min_periods=120).apply(pct_rank, raw=True)
    # the switch for an entry at today's close uses the correlation index through YESTERDAY:
    # FRED posts yields, spreads, the dollar and oil after the equity close, so today's value is not known yet
    d["sig_pct"] = d["dep_pct"].shift(1)
    hi_dep = d["sig_pct"] > DEP_PCT_OFF
    ev = fed_events(d)
    d["fed_on"] = switch(d, ev)
    d["on"] = ~hi_dep
    gross, net = straddle_pnl(d)
    d["net"] = net

    # ladder: one straddle per day, 1/21 size, so ~1 straddle open at a time
    ladder_all = (net / N).groupby(d.index.to_period("M")).sum(min_count=1)
    ladder_sw = (net.where(d["on"], 0.0).where(net.notna()) / N).groupby(d.index.to_period("M")).sum(min_count=1)
    known = d["rv_fwd"].notna()
    last_full = d.index[known][-1].to_period("M")
    ladder_all, ladder_sw = ladder_all[ladder_all.index < last_full], ladder_sw[ladder_sw.index < last_full]


    def ladder(n, take):
        m = (n.where(take, 0.0).where(n.notna()) / N).groupby(d.index.to_period("M")).sum(min_count=1)
        return m[m.index < last_full]

    variants = {
        "always": ladder(net, pd.Series(True, index=d.index)),
        "fed_switch": ladder(net, d["fed_on"]),
        "dep_regime": ladder(net, d["on"]),
        "both": ladder(net, d["fed_on"] & d["on"]),
    }
    haircut = {str(h): perf(ladder(straddle_pnl(d, h)[1], pd.Series(True, index=d.index))) for h in (0.0, 1.0, 2.0, 3.0)}

    # evidence
    post = pd.Series(False, index=d.index)
    jump = []
    for e in ev:
        i = e["i"]
        if e["surprise"]:
            post.iloc[i + 1:i + 11] = True
        if i + 5 < len(d) and not np.isnan(d["dep"].iloc[i - 1]) and not np.isnan(d["dep"].iloc[i + 5]):
            jump.append((e["surprise"], d["dep"].iloc[i + 5] - d["dep"].iloc[i - 1]))
    k = known
    rnd = d["dep"].shift(-5) - d["dep"].shift(1)
    evidence = dict(
        vrp_mean=round(float(d.loc[k, "vrp"].mean()), 2),
        vrp_median=round(float(d.loc[k, "vrp"].median()), 2),
        vrp_positive=round(float((d.loc[k, "vrp"] > 0).mean()), 3),
        vrp_post_surprise=round(float(d.loc[k & post, "vrp"].mean()), 2),
        vrp_other=round(float(d.loc[k & ~post, "vrp"].mean()), 2),
        days_post_surprise=int((k & post).sum()),
        dep_jump_surprise=round(float(np.mean([j for s, j in jump if s])), 4) if any(s for s, _ in jump) else None,
        dep_jump_quiet_fomc=round(float(np.mean([j for s, j in jump if not s])), 4),
        dep_jump_any_day=round(float(rnd.mean()), 4),
        vrp_high_dep=round(float(d.loc[k & hi_dep, "vrp"].mean()), 2),
        vrp_low_dep=round(float(d.loc[k & ~hi_dep, "vrp"].mean()), 2),
        rv_high_dep=round(float(d.loc[k & hi_dep, "rv_fwd"].mean()), 2),
        rv_low_dep=round(float(d.loc[k & ~hi_dep, "rv_fwd"].mean()), 2),
        vix_high_dep=round(float(d.loc[k & hi_dep, "VIXCLS"].mean()), 2),
        vix_low_dep=round(float(d.loc[k & ~hi_dep, "VIXCLS"].mean()), 2),
        days_high_dep=int((k & hi_dep).sum()),
        n_fomc=len(ev), n_surprise=sum(e["surprise"] for e in ev),
        off_days=int((~d["on"]).sum()), fed_off_days=int((~d["fed_on"]).sum()), days=int(len(d)),
    )

    # hypothesis tests on every day, Newey-West standard errors (21-day windows overlap, so plain t-stats would be inflated)
    def nw(y, X, lags=N):
        y, X = np.asarray(y, float), np.asarray(X, float)
        XtX_inv = np.linalg.inv(X.T @ X)
        beta = XtX_inv @ X.T @ y
        u = (y - X @ beta)[:, None] * X
        S = u.T @ u
        for l in range(1, lags + 1):
            w = 1 - l / (lags + 1)
            G = u[l:].T @ u[:-l]
            S += w * (G + G.T)
        se = np.sqrt(np.diag(XtX_inv @ S @ XtX_inv))
        return beta, se
    tk = d.loc[k & d["sig_pct"].notna()]
    hi_t = (tk["sig_pct"] > DEP_PCT_OFF).astype(float).values
    one_ = np.ones(len(tk))
    b1, s1 = nw(d.loc[k, "vrp"].values, np.ones((int(k.sum()), 1)))
    b2, s2 = nw(tk["vrp"].values, np.column_stack([one_, hi_t]))
    b3, s3 = nw(tk["net"].values, np.column_stack([one_, hi_t]))
    tests = dict(h1=dict(n=int(k.sum()), mean=round(float(b1[0]), 2), se=round(float(s1[0]), 2), t=round(float(b1[0] / s1[0]), 2)),
                 h2=dict(n=int(len(tk)), n_high=int(hi_t.sum()),
                         low=round(float(b2[0]), 2), high=round(float(b2[0] + b2[1]), 2),
                         diff=round(float(-b2[1]), 2), se=round(float(s2[1]), 2), t=round(float(-b2[1] / s2[1]), 2),
                         pnl_low=round(float(b3[0]), 1), pnl_high=round(float(b3[0] + b3[1]), 1),
                         pnl_diff=round(float(-b3[1]), 1), pnl_t=round(float(-b3[1] / s3[1]), 2)),
                 h3=dict(n_surprise=sum(1 for s_, _ in jump if s_), n_quiet=sum(1 for s_, _ in jump if not s_),
                         jump_surprise=evidence["dep_jump_surprise"], jump_quiet=evidence["dep_jump_quiet_fomc"]))

    # premium by correlation bucket, distribution by regime, by year
    edges = [0, .2, .4, .6, .8, 1.0001]
    buckets = []
    for lo_, hi_ in zip(edges, edges[1:]):
        m_ = k & (d["sig_pct"] >= lo_) & (d["sig_pct"] < hi_)
        buckets.append(dict(lo=lo_, hi=min(hi_, 1.0), n=int(m_.sum()), vrp=round(float(d.loc[m_, "vrp"].mean()), 2),
                            vix=round(float(d.loc[m_, "VIXCLS"].mean()), 2), rv=round(float(d.loc[m_, "rv_fwd"].mean()), 2),
                            neg=round(float((d.loc[m_, "vrp"] < 0).mean()), 3)))
    bins = list(range(-40, 31, 2))
    vk = d.loc[k]
    hist = dict(bins=bins, on=np.histogram(vk.loc[vk["on"], "vrp"].clip(-40, 29.9), bins)[0].tolist(),
                off=np.histogram(vk.loc[~vk["on"], "vrp"].clip(-40, 29.9), bins)[0].tolist())
    yearly = {str(y): dict(vrp=round(float(g["vrp"].mean()), 2), neg=round(float((g["vrp"] < 0).mean()), 3))
              for y, g in vk.groupby(vk.index.year)}

    # live record since inception. Two views of the same ladder, one 1/21 rung sold at each close while the switch is on:
    #   carry: theta minus gamma, what the trade earns if held to expiry
    #          each rung e earns (1/N) * 1/2 * Gamma_t * S_{t-1}^2 * (sigma_e^2/252 - r_t^2) on day t,
    #          Gamma_t = Black-Scholes gamma at yesterday's price and time left, at the vol the rung was sold at
    #   mtm:   Black-Scholes mark-to-market with today's VIX - haircut, plus the delta hedge (includes vol changes)
    # Rows already published are frozen: they are copied from the last tracker.json, never recomputed.
    raw = d.attrs.get("raw", d)
    S_ = (d["SP500"] * SPY_PER_SPX).values
    sig_ = ((d["VIXCLS"] - IV_HAIRCUT).clip(lower=5) / 100).values
    r_ = np.log(d["SP500"]).diff().values
    dates_ = d.index
    printed = raw["VIXCLS"].reindex(dates_).notna().values & raw["SP500"].reindex(dates_).notna().values
    prev = {}
    try:
        old = json.loads(OUT.read_text())
        if old.get("live_version") == LIVE_VERSION:
            prev = {row["date"]: row for row in old.get("live", [])}
    except Exception:
        pass
    i0 = int(np.searchsorted(dates_, pd.Timestamp(INCEPTION)))
    on_ = d["on"].values.copy()
    for t in range(i0, len(d)):                               # published switch decisions win over recomputed ones
        row = prev.get(str(dates_[t].date()))
        if row:
            on_[t] = row["switch"] == "ON"

    def bs_straddle(S, K, tau, v):
        if tau <= 1e-9:
            return abs(S - K), (1.0 if S > K else -1.0)
        d1 = (math.log(S / K) + 0.5 * v * v * tau) / (v * math.sqrt(tau))
        d2 = d1 - v * math.sqrt(tau)
        Nn = NormalDist().cdf
        return S * (2 * Nn(d1) - 1) - K * (2 * Nn(d2) - 1), 2 * Nn(d1) - 1

    def bs_gamma(S, K, tau, v):                            # straddle gamma = 2 x call gamma
        d1 = (math.log(S / K) + 0.5 * v * v * tau) / (v * math.sqrt(tau))
        return 2 * math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) / (S * v * math.sqrt(tau))

    live, cum_, mcum_ = [], 0.0, 0.0
    for t in range(i0, len(d)):
        key = str(dates_[t].date())
        if key in prev:
            row = prev[key]
            cum_, mcum_ = row["cum"], row.get("mtm_cum", 0.0)
            live.append(row)
            continue
        if not printed[t]:                                    # S&P or VIX not actually posted for this day yet
            break
        pnl = mtm = 0.0
        if t > i0:
            for e in range(max(i0, t - N), t):
                if on_[e]:
                    gamma = 100 * bs_gamma(S_[t - 1], S_[e], (e + N - (t - 1)) / 252, sig_[e])   # today's gamma at the entry vol
                    pnl += 0.5 * gamma * S_[t - 1] ** 2 * (sig_[e] ** 2 / 252 - r_[t] ** 2) / N
                    v0, dl0 = bs_straddle(S_[t - 1], S_[e], (e + N - (t - 1)) / 252, sig_[t - 1])
                    v1, _ = bs_straddle(S_[t], S_[e], (e + N - t) / 252, sig_[t])
                    mtm += 100 * (-(v1 - v0) + dl0 * (S_[t] - S_[t - 1])) / N
        if on_[t]:
            pnl -= COST / N
            mtm -= COST / N
        cum_ += pnl
        mcum_ += mtm
        live.append(dict(date=key, spx=round(float(d["SP500"].iloc[t]), 2),
                         ret=None if t == i0 else round(float(r_[t]) * 100, 2),
                         vix=round(float(d["VIXCLS"].iloc[t]), 2), rv=round(float(d["rv_trail"].iloc[t]), 2),
                         dep_pct=None if np.isnan(d["sig_pct"].iloc[t]) else round(float(d["sig_pct"].iloc[t]), 3),
                         switch="ON" if on_[t] else "OFF",
                         open=int(sum(on_[e] for e in range(max(i0, t - N + 1), t + 1))),
                         pnl=round(pnl, 2), cum=round(cum_, 2), mtm=round(mtm, 2), mtm_cum=round(mcum_, 2)))

    # wrong-if checks, on information known tonight
    vrp_known = d.loc[k, "vrp"]
    recent = vrp_known.iloc[-126:]
    three_y = d.index >= d.index[-1] - pd.Timedelta(days=3 * 365)
    m = variants["dep_regime"].dropna()
    sd = m.std()
    wrong = [
        dict(rule="Premium gone: average premium earned (VIX minus next-month realized) over the last 6 months below 0",
             value=round(float(recent.mean()), 2), threshold="< 0", tripped=bool(recent.mean() < 0)),
        dict(rule="Switch useless: over the last 3 years, the premium in high-correlation regimes is not lower than in normal ones",
             value=f"{d.loc[k & hi_dep & three_y, 'vrp'].mean():.2f} vs {d.loc[k & ~hi_dep & three_y, 'vrp'].mean():.2f}",
             threshold="high >= normal",
             tripped=bool(d.loc[k & hi_dep & three_y, "vrp"].mean() >= d.loc[k & ~hi_dep & three_y, "vrp"].mean())),
        dict(rule="Losing streak: last 3 months of strategy P&L below minus 2 monthly standard deviations",
             value=round(float(m.iloc[-3:].sum()), 1), threshold=f"< {-2 * sd:.0f}",
             tripped=bool(m.iloc[-3:].sum() < -2 * sd)),
    ]

    last = d.iloc[-1]
    nxt = [s for s in FOMC if pd.Timestamp(s) > d.index[-1]]
    sur = [e for e in ev if e["surprise"]]
    now = dict(date=str(d.index[-1].date()), vix=round(float(last["VIXCLS"]), 2), rv_trail=round(float(last["rv_trail"]), 2),
               vrp_trail=round(float(last["vrp_trail"]), 2), dep=round(float(last["dep"]), 3),
               dep_pct_1y=round(float(last["dep_pct"]), 2), dep_off_above=DEP_PCT_OFF,
               switch="ON" if not (last["dep_pct"] > DEP_PCT_OFF) else "OFF",   # decision for the next close
               last_fomc=ev[-1] if ev else None, last_surprise=sur[-1]["date"] if sur else None,
               next_fomc=nxt[0] if nxt else None, spx=round(float(last["SP500"]), 2))

    cut = d.index >= "2022-01-01"
    ch = d.loc[cut]
    f = lambda s: [None if (v is None or (isinstance(v, float) and np.isnan(v))) else round(float(v), 3) for v in s]
    charts = dict(dates=[str(x.date()) for x in ch.index], vix=f(ch["VIXCLS"]), rv_trail=f(ch["rv_trail"]),
                  rv_fwd=f(ch["rv_fwd"]), vrp=f(ch["vrp"]), dep=f(ch["dep"]), on=[bool(x) for x in ch["on"]],
                  fomc=[dict(date=e["date"], move_bp=e["move_bp"], surprise=e["surprise"]) for e in ev if e["date"] >= "2022-01-01"],
                  months=[str(p) for p in ladder_sw.index],
                  cum={k_: f(v.cumsum()) for k_, v in variants.items()}, dep_pct=f(ch["sig_pct"]))
    return dict(now=now, evidence=evidence, tests=tests, inception=INCEPTION, live_version=LIVE_VERSION, live=live, buckets=buckets, hist=hist, yearly=yearly, perf={k_: perf(v) for k_, v in variants.items()}, haircut=haircut,
                wrong_if=wrong, charts=charts,
                params=dict(window=N, dep_window=DEP_WIN, dep_pct_off=DEP_PCT_OFF, surprise_bp=SURPRISE_BP, off_min=OFF_MIN, off_max=OFF_MAX,
                            iv_haircut=IV_HAIRCUT, cost_per_straddle=COST, start=START),
                sources=dict(SOURCES),
                margin_per_straddle=round(float(0.2 * last["SP500"] * SPY_PER_SPX * 100 * 1.0), 0))


def main(fetcher=fetch):
    d = load(fetcher)
    res = build(d)
    OUT.write_text(json.dumps(res, separators=(",", ":")))
    print(json.dumps(dict(now=res["now"], evidence=res["evidence"], perf=res["perf"], haircut=res["haircut"],
                          wrong_if=[(w["rule"][:40], w["value"], w["tripped"]) for w in res["wrong_if"]]), indent=1))


if __name__ == "__main__":
    main()
