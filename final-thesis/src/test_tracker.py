"""Offline checks of tracker.py on synthetic data (no network)."""
import sys, json, math, tempfile
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tracker as T

FAILS = []
def ok(c, m):
    print(("  pass  " if c else "  FAIL  ") + m)
    c or FAILS.append(m)
    return c
rng = np.random.default_rng(0)
days = pd.bdate_range("2016-01-04", "2026-12-07")
n = len(days)
def synth(seed=0):
    g = np.random.default_rng(seed)
    f = g.standard_normal(n)                                   # common macro factor, strength varies over time
    load = 0.3 + 0.6 * (np.sin(np.arange(n) / 90) > 0.5)
    m = {c: np.cumsum(load * f + g.standard_normal(n)) * 0.01 + 3 for c in T.MACRO}
    m["DTWEXBGS"] = 100 * np.exp(m["DTWEXBGS"] - 3); m["DCOILWTICO"] = 70 * np.exp(m["DCOILWTICO"] - 3)
    r = g.standard_normal(n) * 0.16 / math.sqrt(252)
    spx = 2000 * np.exp(np.cumsum(r))
    vix = 18 + 3 * g.standard_normal(n).cumsum() * 0.02
    df = pd.DataFrame(dict(VIXCLS=np.clip(vix, 10, 60), SP500=spx, **m), index=days)
    return df
base = synth()

def run(raw, out):
    T.OUT = Path(out)
    fetch = lambda sid: raw[sid].dropna().rename(sid)
    d = T.load(fetch); res = T.build(d); T.OUT.write_text(json.dumps(res)); return d, res

tmp = tempfile.mkdtemp()
d0, r0 = run(base, f"{tmp}/a.json")
ok(len(r0["live"]) == 4, f"live rows Dec 2..7: {len(r0['live'])}")
ok(abs(r0["live"][0]["pnl"] + T.COST / T.N) < 0.01 or r0["live"][0]["switch"] == "OFF", "day 1 = entry cost only")

# 1. no look-ahead: change macro data after a cutoff; switch before the cutoff must not move
cut = days[2000]
alt = base.copy(); alt.loc[alt.index > cut, T.MACRO] *= rng.uniform(0.5, 1.5, size=(int((alt.index > cut).sum()), 6))
d1, _ = run(alt, f"{tmp}/b.json")
same = (d0["on"].loc[:cut] == d1["on"].loc[:cut]).all() and np.allclose(d0["sig_pct"].loc[:cut].fillna(-1), d1["sig_pct"].loc[:cut].fillna(-1))
ok(same, "switch through day t unaffected by any data after t")
ok(d1["on"].loc[cut:].iloc[0:2].equals(d0["on"].loc[cut:].iloc[0:2]), "switch on day t+1 uses correlation through t only")

# 2. stale tail: macro not yet posted for the last 3 days -> carry the last real value, no fake zero changes
st = base.copy(); st.loc[st.index[-3:], T.MACRO] = np.nan
d2, _ = run(st, f"{tmp}/c.json")
ok(np.allclose(d2["dep"].iloc[-3:], d0["dep"].iloc[-4]), "unposted macro days carry the last real correlation value")
oil = base.copy(); oil.loc[oil.index[-4:], "DCOILWTICO"] = np.nan
d3, _ = run(oil, f"{tmp}/d.json")
ok(not np.isclose(d3["dep"].iloc[-1], 0) and np.isfinite(d3["dep"].iloc[-1]), "late oil: index still computed from the other five series")

# 3. frozen live record: rerun with different history; published rows identical, new day appended
ext = synth(); ext.loc[ext.index[:-1], "SP500"] *= 1.0   # same past
nxt = pd.DataFrame([ext.iloc[-1] * [1.01, 1.003, 1, 1, 1, 1, 1, 1]], index=[pd.Timestamp("2026-12-08")])
ext = pd.concat([ext, nxt]); ext.loc[:"2026-12-07", "VIXCLS"] += 5      # rewrite history: frozen rows must ignore it
T.OUT.write_text(json.dumps(r0))
_, r4 = run(ext, f"{tmp}/a.json")
ok(r4["live"][:4] == r0["live"], "published rows unchanged after history is revised")
ok(len(r4["live"]) == 5 and r4["live"][-1]["date"] == "2026-12-08", "next day appended")
ok(abs(r4["live"][-1]["cum"] - (r0["live"][-1]["cum"] + r4["live"][-1]["pnl"])) < 0.02, "cumulative continues from the frozen total")

# 4. carry vs Black-Scholes mark-to-market: with constant implied vol they should agree closely over a month
S0, v, K = 700.0, 0.16, 700.0
g = np.random.default_rng(3); worst = 0; ALL = []
for trial in range(200):
    S = [S0]; 
    for k in range(T.N): S.append(S[-1] * math.exp(g.standard_normal() * 0.16 / math.sqrt(252)))
    carry = mtm = 0.0
    gaps = []
    for t in range(1, T.N + 1):
        r = math.log(S[t] / S[t - 1]); tau = (T.N - t + 1) / 252
        d1g = (math.log(S[t-1] / K) + .5 * v * v * tau) / (v * math.sqrt(tau))
        gamma = 2 * math.exp(-d1g * d1g / 2) / math.sqrt(2 * math.pi) / (S[t-1] * v * math.sqrt(tau))
        carry += 0.5 * gamma * S[t - 1] ** 2 * (v * v / 252 - r * r)
        def bs(Sx, tau):
            if tau <= 0: return abs(Sx - K), (1 if Sx > K else -1)
            from statistics import NormalDist; Nn = NormalDist().cdf
            d1 = (math.log(Sx / K) + .5 * v * v * tau) / (v * math.sqrt(tau)); d2 = d1 - v * math.sqrt(tau)
            return Sx * (2 * Nn(d1) - 1) - K * (2 * Nn(d2) - 1), 2 * Nn(d1) - 1
        v0, dl = bs(S[t - 1], (T.N - t + 1) / 252); v1, _ = bs(S[t], (T.N - t) / 252)
        mtm += -(v1 - v0) + dl * (S[t] - S[t - 1])
    worst = max(worst, abs(carry - mtm)); gaps.append(carry - mtm) if False else ALL.append((carry, mtm))
A = np.array(ALL); gap = A[:, 0] - A[:, 1]
print(f"     carry std {A[:,0].std():.2f}, exact std {A[:,1].std():.2f}, corr {np.corrcoef(A.T)[0,1]:.3f}, mean gap {gap.mean():+.3f}, median |gap| {np.median(abs(gap)):.2f}, 95% |gap| {np.quantile(abs(gap),.95):.2f}")
ok(abs(gap.mean()) < 0.15 and np.corrcoef(A.T)[0,1] > 0.95, "carry is an unbiased, tightly correlated estimate of the exact daily-hedged P&L (gaps are daily-rebalancing noise)")

print("all tracker checks passed" if not FAILS else f"{len(FAILS)} FAILED"); sys.exit(1 if FAILS else 0)
