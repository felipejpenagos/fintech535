"""Offline checks of live_quotes.py (no network): schedule, sizing without look-ahead, hedge replay."""
import math, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_quotes as LQ

FAILS = []
def ok(c, m):
    print(("  pass  " if c else "  FAIL  ") + m); c or FAILS.append(m)

days = pd.bdate_range("2024-01-02", "2026-12-07").drop(pd.Timestamp("2025-04-18"))   # Good Friday 2025
c = LQ.candidates(days, pd.Timestamp("2024-01-01"), pd.Timestamp("2026-12-07"))
ok(all(e.weekday() in (3, 4) for e, _ in c), "entries on Fridays (Thursday on holidays)")
ok(any(e == pd.Timestamp("2025-04-17") for e, _ in c), "Good Friday rolls back to Thursday")
ok(all(x.weekday() == 4 and 28 <= (x - e).days <= 29 for e, x in c), "expiry on the Friday 28 days later")

dc = LQ.daily_candidates(days, pd.Timestamp("2026-11-30"), pd.Timestamp("2026-12-07"))
ok(len(dc) == 6 and all(x.weekday() == 4 and 25 <= (x - e).days <= 31 for e, x in dc), "daily entries go to the Friday expiry 25-31 days out")

atm = pd.Series(np.r_[np.full(300, 15.0), np.full(50, 30.0)], index=pd.bdate_range("2025-01-01", periods=350))
z = LQ.sizing(atm)
ok(z.iloc[300] == 1.0, "size on the day vol jumps still uses yesterday's vol (no look-ahead)")
ok(abs(z.iloc[301] - 0.25) < 1e-9, "vol doubles -> size (1/2)^2 = 0.25 (floor)")
low = LQ.sizing(pd.Series(np.r_[np.full(300, 20.0), np.full(10, 10.0)], index=pd.bdate_range("2025-01-01", periods=310)))
ok(abs(low.iloc[-1] - 2.0) < 1e-9, "vol halves -> size capped at 2x")

# hedge replay: quotes priced by Black-Scholes at a constant vol, GBM path at the same vol -> P&L ~ 0 on average
rng = np.random.default_rng(7); v = 0.18; res = []
for trial in range(150):
    d = pd.bdate_range("2026-01-06", periods=21)
    S = 500 * np.exp(np.cumsum(np.r_[0, rng.standard_normal(20) * v / math.sqrt(252)]))
    spot = pd.Series(S, index=d); entry, expiry = d[0], d[0] + pd.Timedelta(days=28)
    expiry = d[-1]
    K = float(round(S[0]))
    tot = 0.0
    for cp in ("C", "P"):
        px = [LQ.bs(S[i], K, (expiry - d[i]).days / 365, v, cp)[0] for i in range(len(d))]
        q = pd.DataFrame({"BID": np.array(px) - 0.0, "ASK": np.array(px) + 0.0}, index=d)
        tot += LQ.replay_leg(q, spot, entry, expiry, K, cp).iloc[-1]
    res.append(tot)
res = np.array(res)
ok(abs(res.mean()) < 3 * res.std() / math.sqrt(len(res)) + 5, f"fair-priced straddle, hedged: mean P&L ${res.mean():.2f} (sd ${res.std():.0f}) is ~0")

d = pd.bdate_range("2026-03-03", periods=21); spot = pd.Series(np.linspace(500, 540, 21), index=d)
q = pd.DataFrame({"BID": 10.0, "ASK": 10.4}, index=d[:1])                     # only the entry quote exists
s = LQ.replay_leg(q, spot, d[0], d[-1], 500.0, "C")
ok(s is not None and len(s) == 21, "missing quotes after entry: marked at the last implied vol, path continues")
q2 = pd.concat([q, pd.DataFrame({"BID": [999.0], "ASK": [999.0]}, index=d[-1:])])
s2 = LQ.replay_leg(q2, spot, d[0], d[-1], 500.0, "C")
ok(abs(s2.iloc[-1] - s.iloc[-1]) < 1e-9, "expiry settles at intrinsic, not at the expiry-day quote")
ok(LQ.replay_leg(pd.DataFrame({"BID": [0.0], "ASK": [0.1]}, index=d[:1]), spot, d[0], d[-1], 500.0, "C") is None, "no bid at entry -> no trade")

q3 = pd.DataFrame({"BID": 9.8, "ASK": 10.2}, index=d)
sb, sa = LQ.replay_leg(q3, spot, d[0], d[-1], 500.0, "C"), LQ.replay_leg(q3, spot, d[0], d[-1], 500.0, "C", "ask")
ok(abs((sa.iloc[-1] - sb.iloc[-1]) - 40.0) < 1e-6, "buying at the ask costs the full spread vs selling at the bid ($0.40 x 100)")
rng2 = np.random.default_rng(1); idx = pd.period_range("2024-01", periods=24, freq="M")
w = LQ.bucket_weights({"SPY": pd.Series(rng2.normal(0, .01, 24), idx), "QQQ": pd.Series(rng2.normal(0, .01, 24), idx), "IWM": pd.Series(rng2.normal(0, .02, 24), idx)})
ok(abs(sum(w.values()) - 1) < 1e-3 and abs(w["SPY"] - w["QQQ"]) < 1e-9, "bucket weights sum to 1; SPY and QQQ split the large-cap bucket")
ok(w["IWM"] < w["SPY"] + w["QQQ"], "the riskier bucket gets less weight")
print("all live-quote checks passed" if not FAILS else f"{len(FAILS)} FAILED"); sys.exit(1 if FAILS else 0)
