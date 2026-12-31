"""
live_quotes.py -- the thesis on real SPY option quotes (LSEG), refreshed nightly.

    python3 final-thesis/src/live_quotes.py        # needs LSEG_APP_KEY / LSEG_USERNAME / LSEG_PASSWORD

What it does
    Every Friday close (Thursday if Friday is a holiday) a one-month at-the-money SPY straddle is a candidate:
    strike = SPY close rounded to $1, expiry on the Friday 28 days later. Each candidate is replayed on LSEG's daily
    bid/ask: sold at the BID, delta-hedged at each close with SPY using Black-Scholes delta at the leg's own
    implied vol, marked at mid, settled at intrinsic.

    Three rule sets are applied to the same candidates:
      always      sell every candidate at 1x                      (the raw premium; the control book)
      thesis (v4) VIX closed at a fresh 1-month high yesterday -> BUY the straddle at the ask (1x), delta-hedged:
                  the premium turns negative while risk is rising (Cheng 2019). Otherwise SELL only if
                  cross-asset correlation is below its 80th percentile (tracker.json switch) AND SPY closed above
                  its 200-day average yesterday (crashes cluster in downtrends), sized by
                  clip((median ATM vol 1y / ATM vol)^2, 0.25, 2) x clip(2 x COR1M percentile, 0, 2)
                  (the index premium is a price for correlation risk: sell more when it is expensive)
      v3          the previous rule (no trend filter, no correlation sizing), kept for comparison

    Outputs (final-thesis/quotes.json, derived numbers only; raw LSEG quotes are never written or printed):
      record     the live record since QUOTE_INCEPTION: thesis (v4), control (always), and v3
      trailing   the last 3 years of candidates, re-scored every night: a rolling out-of-sample check
      wrong_if   the thesis's falsification tests, on real quotes
"""
import datetime as dt
import json
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "quotes.json"
TRACKER = HERE.parent / "tracker.json"
sys.path.insert(0, str(HERE.parents[1] / "hw5-final-cycle" / "src"))

QUOTE_INCEPTION = "2026-12-08"    # live record on real quotes starts with the 8 Dec 2026 close
DAYS = 28                         # calendar days to expiry
Q = 0.013                         # SPY dividend yield, accrued daily on the hedge
R = 0.0375                        # risk-free rate for the Black-Scholes delta and IV
HEDGE_COST = 0.01                 # $ per SPY share traded
SIZE_LO, SIZE_HI = 0.25, 2.0
# falsification thresholds, each calibrated to trip in ~5% of history (research/, 2006-2026 synthetic and 2015-2026 real quotes)
PREMIUM_GONE = -0.0020            # 3-year average P&L per always-selling trade, fraction of notional
LOSING_STREAK = -0.0200           # 3-month live P&L of the thesis rule, fraction of notional (~1 straddle open)
SIZE_CAP = 2.0                    # combined size multiplier cap (was 4): same Sharpe, smaller margin peaks (research Finding 15)
N_ = NormalDist().cdf


# ---------------------------------------------------------------- pricing

def bs(S, K, T, v, cp, r=R, q=Q):
    """Price and delta of one option."""
    if T <= 0 or v <= 0:
        if cp == "C":
            return max(S - K, 0.0), (1.0 if S > K else 0.0)
        return max(K - S, 0.0), (-1.0 if S < K else 0.0)
    d1 = (math.log(S / K) + (r - q + v * v / 2) * T) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    if cp == "C":
        return S * math.exp(-q * T) * N_(d1) - K * math.exp(-r * T) * N_(d2), math.exp(-q * T) * N_(d1)
    return K * math.exp(-r * T) * N_(-d2) - S * math.exp(-q * T) * N_(-d1), -math.exp(-q * T) * N_(-d1)


def implied_vol(price, S, K, T, cp, q=Q):
    intrinsic = max(S - K, 0.0) if cp == "C" else max(K - S, 0.0)
    if not np.isfinite(price) or T <= 0 or price <= intrinsic * 0.999:
        return np.nan
    lo, hi = 0.01, 3.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if bs(S, K, T, mid, cp, q=q)[0] > price:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def replay_leg(quotes, spot, entry, expiry, K, cp, price="bid", q=Q):
    """Daily P&L-to-date of one short contract (100 shares), delta-hedged at each close.

    quotes: DataFrame indexed by date with BID, ASK for this contract (entry .. today)
    spot:   Series of SPY closes
    Returns Series (date -> P&L to date in $) or None when the entry has no usable bid."""
    days = spot.loc[entry:min(expiry, spot.index[-1])].index
    if len(days) == 0 or entry not in quotes.index:
        return None
    quotes = quotes.astype("float64")
    bid, ask = quotes.loc[entry, "BID"], quotes.loc[entry, "ASK"]
    if not (np.isfinite(bid) and np.isfinite(ask) and bid > 0 and ask >= bid):
        return None
    mid0 = (bid + ask) / 2
    vol = implied_vol(mid0, spot[entry], K, (expiry - entry).days / 365, cp, q)
    if not np.isfinite(vol):
        return None
    cash, hedge, prev, out = (bid if price == "bid" else ask) * 100, 0.0, None, {}
    for t in days:
        S = spot[t]
        if prev is not None:
            cash += hedge * spot[prev] * q / 252                  # dividends on the hedge shares
        T = (expiry - t).days / 365
        if t >= expiry:                                          # expiry: settle at intrinsic, close the hedge
            payoff = (max(S - K, 0.0) if cp == "C" else max(K - S, 0.0)) * 100
            out[t] = cash + hedge * S - payoff
            break
        qt = quotes.loc[t] if t in quotes.index else None
        if qt is not None and np.isfinite(qt["BID"]) and np.isfinite(qt["ASK"]) and qt["BID"] > 0 and qt["ASK"] >= qt["BID"]:
            mid = (qt["BID"] + qt["ASK"]) / 2
            v_new = implied_vol(mid, S, K, T, cp, q)
            if np.isfinite(v_new):
                vol = v_new
        else:
            mid = bs(S, K, T, vol, cp, q=q)[0]                     # no quote today: mark at yesterday's vol
        target = bs(S, K, T, vol, cp, q=q)[1] * 100                # short option -> hold +delta x 100 shares
        cash -= (target - hedge) * S + abs(target - hedge) * HEDGE_COST
        hedge = target
        out[t] = cash + hedge * S - mid * 100                     # mark to market
        prev = t
    return pd.Series(out)


# ---------------------------------------------------------------- schedule and rules

def candidates(trading_days, start, today):
    """Weekly Friday entries (Thursday when Friday is a holiday), expiry on the Friday 28 days later --
    the schedule used in the research, where LSEG keeps expired-contract history."""
    out = []
    for fri in pd.date_range(start, today, freq="W-FRI"):
        e = trading_days[trading_days <= fri]
        if len(e) == 0 or (fri - e[-1]).days > 3:
            continue
        out.append((e[-1], fri + pd.Timedelta(days=DAYS)))
    return out


def daily_candidates(trading_days, start, today):
    """Live record: an entry every trading day, into the Friday expiry nearest to 28 days out (25-31 days).
    SPY's Monday-Thursday expiries are listed only about two weeks ahead, so one-month options exist on Fridays."""
    out = []
    for e in trading_days[(trading_days >= start) & (trading_days <= today)]:
        target = e + pd.Timedelta(days=DAYS)
        shift = 4 - target.weekday()
        shift = shift - 7 if shift > 3 else shift
        out.append((e, target + pd.Timedelta(days=shift)))
    return out


LIVE_OPEN = 20                    # daily entries overlap ~20 trading days: scale to about one straddle open


def pct_rank(w):
    if np.isnan(w[-1]):
        return np.nan
    past = w[:-1][np.isfinite(w[:-1])]
    return (past <= w[-1]).mean() if len(past) else np.nan


def sizing(atm):
    """(median ATM vol over the past year / ATM vol yesterday)^2, clipped. Uses data through the day before entry."""
    lag = atm.shift(1)
    med = lag.rolling(252, min_periods=120).median()
    return ((med / lag) ** 2).clip(SIZE_LO, SIZE_HI)


def switch_series(tracker):
    """Switch decision per entry date from tracker.json (correlation through the previous day)."""
    c = tracker["charts"]
    on = pd.Series(c["on"], index=pd.to_datetime(c["dates"]))
    return on, tracker["now"]["switch"] == "ON"


def summarize(df, col):
    """Per-entry P&L (fraction of notional) -> monthly stats, ~1 straddle open (weekly entries, 4 overlapping)."""
    x = df[col].dropna()
    if len(x) < 8:
        return None
    m = x.groupby(x.index.to_period("M")).sum() / 4
    eq = m.cumsum()
    return dict(entries=int((df[col].fillna(0) != 0).sum()), mean_bp=round(float(x[x != 0].mean() * 1e4), 1) if (x != 0).any() else None,
                ann_ret_pct=round(float(m.mean() * 12 * 100), 2), ann_vol_pct=round(float(m.std() * math.sqrt(12) * 100), 2),
                sharpe=round(float(m.mean() / m.std() * math.sqrt(12)), 2) if m.std() > 0 else None,
                maxdd_pct=round(float((eq - eq.cummax()).min() * 100), 2))


# ---------------------------------------------------------------- LSEG

def open_session():
    import lseg.data as ld
    s = ld.session.platform.Definition(
        app_key=os.environ["LSEG_APP_KEY"],
        grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
        signon_control=True).get_session()
    import time
    for k in range(3):                       # the login sometimes fails right after another job used the account
        s.open()
        if str(s.open_state).endswith("Opened"):
            break
        time.sleep(60)
    ld.session.set_default(s)
    return s


ERRORS = {}


def bars(ric, start, end, fields=None, tries=4):
    import time
    from lseg.data.content import historical_pricing as hp
    for k in range(tries):
        try:
            kw = dict(universe=ric, start=str(start.date() if hasattr(start, "date") else start),
                      end=str(end.date() if hasattr(end, "date") else end), interval=hp.Intervals.DAILY)
            if fields:
                kw["fields"] = fields
            df = hp.summaries.Definition(**kw).get_data().data.df
            if df is None or df.empty:
                ERRORS["empty"] = ERRORS.get("empty", 0) + 1
                return None
            df.index = pd.to_datetime(df.index).tz_localize(None).normalize() if getattr(df.index, "tz", None) else pd.to_datetime(df.index).normalize()
            return df.apply(pd.to_numeric, errors="coerce").astype("float64").groupby(level=0).last()   # LSEG may return pd.NA
        except Exception as e:
            msg = str(e)
            if "70005" in msg:
                ERRORS["not found"] = ERRORS.get("not found", 0) + 1
                if len(ERRORS.setdefault("_samples", [])) < 3:
                    ERRORS["_samples"].append(f"{ric}: {msg[:160]}")
                return None
            key = type(e).__name__ + (" 429" if "429" in msg else "")
            ERRORS[key] = ERRORS.get(key, 0) + 1
            time.sleep(2 * (k + 1))                               # rate limits: back off before retrying
    return None


SLEEVES = {   # name: (underlying RICs to try, ATM implied vol RIC, dividend yield, option root)
    "SPY": (["SPY"], "SPXATMIV.U", 0.013, "SPY"),
    "QQQ": (["QQQ.O", "QQQ"], "QQQATMIV.U", 0.006, "QQQ"),
    "IWM": (["IWM", "IWM.P"], "IWMATMIV.U", 0.013, "IWM"),
}
BUCKETS = {"SPY": "large", "QQQ": "large", "IWM": "small"}   # SPY and QQQ crash together: one risk bucket


def run_sleeve(name, shared, today, start, prev_out):
    """Replay one underlying: Friday trades over three years (rolling check) and daily trades since inception (live)."""
    from rics import build_ric
    rics, iv_ric, qy, root = SLEEVES[name]
    und = None
    for r in rics:
        b = bars(r, start - pd.Timedelta(days=320), today, ["TRDPRC_1"])
        if b is not None and "TRDPRC_1" in b and b["TRDPRC_1"].notna().sum() > 300:
            und = b["TRDPRC_1"].dropna()
            break
    ivb = bars(iv_ric, start - pd.Timedelta(days=500), today, ["30D_A_IM_C", "30D_A_IM_P"])
    if und is None or ivb is None:
        print(f"{name}: no underlying or implied-vol history, skipped")
        return None
    atm = ivb[["30D_A_IM_C", "30D_A_IM_P"]].mean(axis=1)
    size = sizing(atm)
    trend = (und > und.rolling(200).mean()).shift(1).fillna(False)              # above its own 200-day average yesterday
    on, on_next, spike, zcor, cor_pct = shared["on"], shared["on_next"], shared["spike"], shared["zcor"], shared["cor_pct"]

    fridays = candidates(und.index, today - pd.Timedelta(days=3 * 365), today)
    live_c = daily_candidates(und.index, pd.Timestamp(QUOTE_INCEPTION), today)
    seen = {e for e, _ in fridays}
    cands = fridays + [c for c in live_c if c[0] not in seen]
    fri_set, live_set = seen, {e for e, _ in live_c}

    # settled trades are final: reuse their derived P&L instead of re-requesting LSEG history
    key = "settled" if name == "SPY" else f"settled_{name}"
    cache = {row["entry"]: row for row in (prev_out.get(key) or [])}
    todo = [c for c in cands if str(c[0].date()) not in cache or "pnl_long" not in cache[str(c[0].date())]]

    def job(c):
        """Sell the listed strike nearest to the close that has entry-day quotes for both legs.
        After a big move the exact at-the-money strike is often listed only the next day."""
        entry, expiry = c
        S0 = und[entry]
        k0 = float(round(S0))
        why = []   # LSEG returns nothing for very short windows (e.g. one day): request a wider window, then use entry..expiry
        strikes = sorted({k0 + d for d in range(-5, 6)}, key=lambda k: (abs(k - S0), k))
        for ex in (expiry, expiry - pd.Timedelta(days=1)):                        # holiday Friday -> Thursday
            for K in strikes:
                qc = bars(build_ric(root, ex.date(), K, "C", as_of=today.date()), entry - pd.Timedelta(days=7), min(ex, today) + pd.Timedelta(days=1), ["BID", "ASK"])
                if qc is None:
                    why.append(f"{ex.date()} {K:g}C none")
                    if K == strikes[0]:
                        break                                                   # expiry not listed: try the other expiry
                    continue
                if entry not in qc.index:
                    why.append(f"{K:g}C no entry-day row (rows {[str(i.date()) for i in qc.index][:3]})")
                    continue                                                    # strike listed later: try the next nearest
                qp = bars(build_ric(root, ex.date(), K, "P", as_of=today.date()), entry - pd.Timedelta(days=7), min(ex, today) + pd.Timedelta(days=1), ["BID", "ASK"])
                if qp is None or entry not in qp.index:
                    why.append(f"{K:g}P missing")
                    continue
                lc, lp = replay_leg(qc, und, entry, ex, K, "C", q=qy), replay_leg(qp, und, entry, ex, K, "P", q=qy)
                ac, ap = replay_leg(qc, und, entry, ex, K, "C", "ask", qy), replay_leg(qp, und, entry, ex, K, "P", "ask", qy)
                if lc is not None and lp is not None:
                    long_ = -(ac.add(ap)) if ac is not None and ap is not None else None
                    return entry, ex, K, lc.add(lp), long_
                why.append(f"{K:g} replay failed (call {lc is not None}, put {lp is not None})")
        if entry >= pd.Timestamp(QUOTE_INCEPTION):
            print(f"  {name} live entry {entry.date()} not replayed: {'; '.join(why[:6])}")
        return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        res = [r for r in pool.map(job, todo) if r is not None]
    print(f"{name}: live entries {len(live_c)}; candidates {len(cands)}, cached {len(cands) - len(todo)}, requested {len(todo)}, replayed {len(res)}")
    for row in cache.values():                                   # cached trades back in as fixed paths
        e = pd.Timestamp(row["entry"])
        if e < today - pd.Timedelta(days=3 * 365 + 40) or "pnl_long" not in row or any(r[0] == e for r in res):
            continue
        path = pd.Series(row["path"]) if row.get("path") else pd.Series({row["expiry"]: row["pnl"]})
        lpath = pd.Series(row["path_long"]) if row.get("path_long") else pd.Series({row["expiry"]: row["pnl_long"]})
        path.index, lpath.index = pd.to_datetime(path.index), pd.to_datetime(lpath.index)
        res.append((e, pd.Timestamp(row["expiry"]), row["K"], path * row["S0"] * 100, lpath * row["S0"] * 100))

    rows, paths = [], {}
    S0s = {pd.Timestamp(r["entry"]): r["S0"] for r in cache.values()}
    for entry, expiry, K, path, lpath in res:
        S0 = S0s.get(entry, und.get(entry, np.nan))
        sw = bool(on.get(entry, on_next)) if entry <= on.index[-1] else on_next
        z = float(size.get(entry, np.nan)) if np.isfinite(size.get(entry, np.nan)) else 1.0
        cp_ = cor_pct.get(entry, np.nan)
        tu = bool(trend.get(entry, False)); zc = float(zcor.get(entry, np.nan)) if np.isfinite(zcor.get(entry, np.nan)) else 1.0
        done = bool(expiry <= und.index[-1])
        final = float(path.iloc[-1]) / (S0 * 100)
        sp = bool(spike.get(entry, False)) and lpath is not None
        lfinal = float(lpath.iloc[-1]) / (S0 * 100) if lpath is not None else np.nan
        rows.append(dict(entry=entry, expiry=expiry, K=K, S0=S0, switch=sw, size=round(z, 3), cor_pct=cp_, done=done,
                         fri=entry in fri_set, live=entry in live_set, spike=sp, trend=tu, always=final, long=lfinal,
                         thesis=lfinal if sp else (final * min(z * zc, SIZE_CAP) if (sw and tu) else 0.0),
                         v3=lfinal if sp else (final * z if sw else 0.0)))
        paths[entry] = (path / (S0 * 100), z, sw, cp_, (lpath / (S0 * 100)) if lpath is not None else None, sp, tu, zc)
    if not rows:
        return None
    df = pd.DataFrame(rows).set_index("entry").sort_index()
    comp = df[df.done & df.fri]
    trailing = {k: summarize(comp, k) for k in ("always", "thesis", "v3")}
    monthly = {k: comp[k].groupby(comp.index.to_period("M")).sum() / 4 for k in ("always", "thesis", "v3")}

    live = {}
    for rule in ("thesis", "always", "v3"):
        daily = pd.Series(0.0, index=und.loc[QUOTE_INCEPTION:].index)
        taken = []
        for entry, (pth, z, sw, cp_, lpth, sp, tu, zc) in sorted(paths.items()):
            if entry not in live_set:
                continue
            if rule != "always" and sp:
                side, zz, take, use = "BUY", 1.0, True, lpth
            else:
                side, use = "SELL", pth
                take = rule == "always" or (sw and (rule == "v3" or tu))
                zz = 1.0 if rule == "always" else (z if rule == "v3" else min(z * zc, SIZE_CAP))
                take = take and zz > 0
            taken.append(dict(entry=str(entry.date()), strike=float(df.loc[entry, "K"]), expiry=str(df.loc[entry, "expiry"].date()),
                              switch="ON" if sw else "OFF", trend="UP" if tu else "DOWN", spike=bool(sp), side=side if take else "-",
                              size=round(zz, 2) if take else 0.0, taken=bool(take),
                              pnl_bp=round(float(use.iloc[-1]) * zz * 1e4, 1) if take else None,
                              status="settled" if df.loc[entry, "done"] else "open"))
            if take:
                daily = daily.add((use * zz / LIVE_OPEN).reindex(daily.index).ffill().fillna(0.0), fill_value=0.0)
        live[rule] = dict(entries=taken, dates=[str(d.date()) for d in daily.index], cum_bp=[round(float(v) * 1e4, 2) for v in daily])

    settled = []
    for entry, (pth, z, sw, cp_, lpth, sp, tu, zc) in paths.items():
        if df.loc[entry, "done"] and lpth is not None:
            keep_path = entry in live_set
            settled.append(dict(entry=str(entry.date()), expiry=str(df.loc[entry, "expiry"].date()), K=float(df.loc[entry, "K"]),
                                S0=round(float(df.loc[entry, "S0"]), 2), pnl=round(float(pth.iloc[-1]), 6), pnl_long=round(float(lpth.iloc[-1]), 6),
                                path={str(k.date()): round(float(v), 6) for k, v in pth.items()} if keep_path else None,
                                path_long={str(k.date()): round(float(v), 6) for k, v in lpth.items()} if keep_path else None))
    return dict(name=name, und=und, df=df, comp=comp, trailing=trailing, monthly=monthly, live=live,
                settled=sorted(settled, key=lambda r: r["entry"]), live_set=live_set,
                next_trend="UP" if und.iloc[-1] > und.iloc[-200:].mean() else "DOWN",
                next_size=round(float(size.iloc[-1]) if np.isfinite(size.iloc[-1]) else 1.0, 2),
                counts=dict(candidates=len(cands), replayed=len(res), settled=int(df.done.sum()), live_entries=len(live_set),
                            live_missing=sorted(str(e.date()) for e in live_set if e not in paths)))


def bucket_weights(monthly):
    """Equal risk between buckets (large caps, small caps); equal split inside a bucket. Trailing volatility only."""
    names = list(monthly)
    buckets = {}
    for n in names:
        buckets.setdefault(BUCKETS.get(n, n), []).append(n)
    inv = {}
    for bk, ns in buckets.items():
        m = pd.concat([monthly[n] for n in ns], axis=1).mean(axis=1)
        sd = float(m.iloc[-36:].std()) if len(m) >= 12 else np.nan
        inv[bk] = 1 / sd if sd and np.isfinite(sd) and sd > 0 else 0.0
    tot = sum(inv.values()) or 1.0
    return {n: round(inv[BUCKETS.get(n, n)] / tot / len(buckets[BUCKETS.get(n, n)]), 4) for n in names}


def main():
    today = pd.Timestamp(dt.date.today())
    s = open_session()
    start = today - pd.Timedelta(days=int(3.4 * 365))
    cor = bars(".COR1M", start - pd.Timedelta(days=500), today, ["TRDPRC_1"])
    if cor is None:
        # Logged in but no data came back (e.g. the account lost its historical-pricing permission).
        # Keep the record as it is, flag it for the page, and end cleanly instead of crashing.
        q = json.loads(OUT.read_text())
        q["feed"] = dict(ok=False, checked=str(today.date()), errors={k: v for k, v in ERRORS.items() if k != "_samples"})
        OUT.write_text(json.dumps(q, separators=(",", ":")))
        print(f"::warning title=LSEG returned no data::Record left at {q.get('asof')}. Errors: {q['feed']['errors']}")
        return
    cor = cor["TRDPRC_1"]
    cor_pct = cor.rolling(252, min_periods=120).apply(pct_rank, raw=True).shift(1)
    vix = bars(".VIX", start - pd.Timedelta(days=60), today, ["TRDPRC_1"])["TRDPRC_1"]
    tracker = json.loads(TRACKER.read_text())
    on, on_next = switch_series(tracker)
    shared = dict(on=on, on_next=on_next, cor_pct=cor_pct, zcor=(2 * cor_pct).clip(0, 2),
                  spike=(vix >= vix.rolling(21).max() - 1e-9).shift(1).fillna(False))   # VIX closed at a fresh 1-month high yesterday
    try:
        prev_out = json.loads(OUT.read_text())
    except Exception:
        prev_out = {}
    sl = {}
    for name in SLEEVES:
        r = run_sleeve(name, shared, today, start, prev_out)
        if r is not None:
            sl[name] = r
    s.close()
    print(f"request outcomes {ERRORS}")
    S = sl["SPY"]
    comp, live, spy = S["comp"], S["live"], S["und"]

    # falsification tests (SPY sleeve, the thesis instrument), thresholds calibrated to a ~5% false-alarm rate
    last3y = comp[comp.index >= today - pd.Timedelta(weeks=156)]
    kept, skipped = last3y[last3y.switch]["always"], last3y[~last3y.switch]["always"]
    lc = pd.Series(live["thesis"]["cum_bp"], index=pd.to_datetime(live["thesis"]["dates"]), dtype=float) / 1e4
    base = lc[lc.index <= today - pd.Timedelta(days=91)]
    last3m = float(lc.iloc[-1] - (base.iloc[-1] if len(base) else 0.0)) if len(lc) else 0.0
    wrong = [
        dict(rule="Premium gone: average P&L per always-selling trade over the last 3 years (real quotes)",
             value=f"{last3y['always'].mean() * 1e4:+.1f} bp", threshold=f"< {PREMIUM_GONE * 1e4:.0f} bp",
             tripped=bool(len(last3y) >= 52 and last3y["always"].mean() < PREMIUM_GONE)),
        dict(rule="Switch useless: over the last 3 years, trades the switch kept earned no more than trades it skipped",
             value=f"{kept.mean() * 1e4:+.1f} vs {skipped.mean() * 1e4:+.1f} bp", threshold="kept <= skipped",
             tripped=bool(len(skipped) >= 8 and kept.mean() <= skipped.mean())),
        dict(rule="Losing streak: live record over the last 3 months (thesis rule, ~1 straddle open)",
             value=f"{last3m * 1e4:+.1f} bp", threshold=f"< {LOSING_STREAK * 1e4:.0f} bp", tripped=bool(last3m < LOSING_STREAK)),
    ]

    # portfolio of sleeves: bucket risk weights from the trailing three years of thesis-rule P&L
    w = bucket_weights({n: r["monthly"]["thesis"] for n, r in sl.items()})
    M = pd.DataFrame({n: r["monthly"]["thesis"] for n, r in sl.items()}).dropna()
    wr = []                                                     # weights for each month from the months before it only
    for i in range(len(M)):
        hist = M.iloc[max(0, i - 36):i]
        wr.append(bucket_weights({n: hist[n] for n in M.columns}) if len(hist) >= 12 else None)
    pm = pd.Series([sum(wi[n] * M.iloc[i][n] for n in M.columns) if wi else np.nan for i, wi in enumerate(wr)], index=M.index).dropna()
    p_tr = dict(sharpe=round(float(pm.mean() / pm.std() * math.sqrt(12)), 2) if pm.std() > 0 else None,
                ann_ret_pct=round(float(pm.mean() * 12 * 100), 2), ann_vol_pct=round(float(pm.std() * math.sqrt(12) * 100), 2),
                maxdd_pct=round(float((pm.cumsum() - pm.cumsum().cummax()).min() * 100), 2))
    ldates = live["thesis"]["dates"]
    pl = sum(w[n] * pd.Series(sl[n]["live"]["thesis"]["cum_bp"], index=sl[n]["live"]["thesis"]["dates"]).reindex(ldates).ffill().fillna(0.0) for n in sl)
    corr = pd.DataFrame({n: r["monthly"]["thesis"] for n, r in sl.items()}).dropna().corr().round(2)

    months = [str(p) for p in comp["always"].groupby(comp.index.to_period("M")).sum().index]
    out = dict(asof=str(spy.index[-1].date()), inception=QUOTE_INCEPTION,
               next_spike=bool(vix.iloc[-1] >= vix.iloc[-21:].max() - 1e-9), next_trend=S["next_trend"],
               next_cor_size=round(float(min(2.0, max(0.0, 2 * cor.rolling(252, min_periods=120).apply(pct_rank, raw=True).iloc[-1]))), 2),
               next_entry_switch="ON" if on_next else "OFF", next_size=S["next_size"],   # variance part; x next_cor_size
               settled=S["settled"], live=live, trailing=S["trailing"], trailing_months=months,
               trailing_cum_pct={k: [round(float(v) * 100, 3) for v in S["monthly"][k].cumsum()] for k in ("always", "thesis", "v3")},
               wrong_if=wrong, counts=S["counts"],
               sleeves={n: dict(trailing=r["trailing"], next_trend=r["next_trend"], next_size=r["next_size"], counts=r["counts"],
                                live_thesis_cum_bp=r["live"]["thesis"]["cum_bp"], live_dates=r["live"]["thesis"]["dates"],
                                entries=r["live"]["thesis"]["entries"][-10:])
                        for n, r in sl.items()},
               portfolio=dict(weights=w, buckets=BUCKETS, trailing=p_tr, months=[str(p) for p in pm.index],
                              cum_pct=[round(float(v) * 100, 3) for v in pm.cumsum()],
                              live_dates=ldates, live_cum_bp=[round(float(v), 2) for v in pl], corr=corr.to_dict()))
    for n, r in sl.items():
        if n != "SPY":
            out[f"settled_{n}"] = r["settled"]
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    print(json.dumps(dict(sleeves={n: r["trailing"]["thesis"] for n, r in sl.items()}, portfolio=p_tr, weights=w,
                          wrong=[(x["rule"][:30], x["value"], x["tripped"]) for x in wrong]), indent=1, default=str))


if __name__ == "__main__":
    main()
