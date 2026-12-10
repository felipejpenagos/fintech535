# region imports
from AlgorithmImports import *
from math import log, sqrt, exp, erf
# endregion

# "Sell the Premium, Skip the Herd" — independent replication on QuantConnect's LEAN engine and data.
#
# Rule (same as research/analysis, SPY, weekly):
#   Every Friday near the close, look at a 1-month ATM straddle (expiry = the Friday ~28 days out).
#   - VIX closed yesterday at a 21-day high          -> BUY the straddle at the ask, size 1
#   - else SPX closed yesterday above its 200-day avg -> SELL the straddle at the bid,
#                                                        size = clip((1y median VIX / VIX)^2, 0.25, 2)
#   - else stay flat.
#   Every open straddle is delta-hedged with SPY shares once a day and held to expiry.
# Not replicated here (no QuantConnect data for it): the COR1M implied-correlation switch and sizing.
# Our own engine on the exact same rule, 2015-01 to 2026-11 on LSEG quotes: Sharpe 0.85, 465 sells, 46 buys, 104 flat.

R, Q = 0.04, 0.013                       # flat rate and SPY dividend yield, used only for hedge deltas
NOTIONAL = 1_000_000                     # dollars of SPY per straddle at size 1


def ncdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def bs(S, K, T, v, cp):
    if T <= 0 or v <= 0:
        return max(S - K, 0) if cp == "C" else max(K - S, 0)
    d1 = (log(S / K) + (R - Q + v * v / 2) * T) / (v * sqrt(T)); d2 = d1 - v * sqrt(T)
    if cp == "C":
        return S * exp(-Q * T) * ncdf(d1) - K * exp(-R * T) * ncdf(d2)
    return K * exp(-R * T) * ncdf(-d2) - S * exp(-Q * T) * ncdf(-d1)


def delta(S, K, T, price, cp):
    if T <= 1e-6:                        # expiring: intrinsic delta, so exercise/assignment nets against the hedge
        return (1.0 if S > K else 0.0) if cp == "C" else (-1.0 if S < K else 0.0)
    lo, hi = 0.01, 3.0                   # implied vol by bisection on the mid
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, cp) < price else (lo, mid)
    v = (lo + hi) / 2
    d1 = (log(S / K) + (R - Q + v * v / 2) * T) / (v * sqrt(T))
    return exp(-Q * T) * (ncdf(d1) if cp == "C" else ncdf(d1) - 1)


class SellThePremium(QCAlgorithm):

    def initialize(self):
        self.set_start_date(2015, 1, 1)
        self.set_end_date(2026, 11, 30)
        self.set_cash(10_000_000)
        self.set_risk_free_interest_rate_model(ConstantRiskFreeRateInterestRateModel(0))   # Sharpe on raw returns, like ours
        self.settings.minimum_order_margin_portfolio_percentage = 0

        eq = self.add_equity("SPY", Resolution.HOUR, data_normalization_mode=DataNormalizationMode.RAW)
        eq.set_fee_model(ConstantFeeModel(0))
        self.spy = eq.symbol
        opt = self.add_option("SPY", Resolution.HOUR)
        opt.set_filter(lambda u: u.include_weeklys().strikes(-4, 4).expiration(20, 35))
        opt.set_fee_model(ConstantFeeModel(0))                       # our engine has no commissions; spread is the cost
        opt.set_option_assignment_model(NullOptionAssignmentModel())  # hold to expiry, like our engine
        self.canon = opt.symbol
        self.spx = self.add_index("SPX", Resolution.DAILY).symbol
        self.vix = self.add_index("VIX", Resolution.DAILY).symbol

        self.counts = {"SELL": 0, "BUY": 0, "FLAT": 0, "NO_CHAIN": 0}
        self.schedule.on(self.date_rules.every(DayOfWeek.FRIDAY), self.time_rules.before_market_close(self.spy, 20), self.enter)
        self.schedule.on(self.date_rules.every_day(self.spy), self.time_rules.before_market_close(self.spy, 10), self.hedge)

    # ---------- signals, all from closes before today ----------
    def closes(self, sym, n):
        h = self.history(sym, n + 5, Resolution.DAILY)
        if h.empty:
            return None
        c = h["close"].droplevel(0) if isinstance(h.index, pd.MultiIndex) else h["close"]
        # LEAN history only returns completed bars, so the last close is yesterday's: no look-ahead
        return c.iloc[-n:] if len(c) >= n else None

    def signal(self):
        vix = self.closes(self.vix, 260)
        spx = self.closes(self.spx, 200)
        if vix is None or spx is None:
            return "FLAT", 0.0
        if vix.iloc[-1] >= vix.iloc[-21:].max() - 1e-9:
            return "BUY", 1.0
        if spx.iloc[-1] > spx.mean():
            z = (vix.iloc[-252:].median() / vix.iloc[-1]) ** 2
            return "SELL", min(max(z, 0.25), 2.0)
        return "FLAT", 0.0

    # ---------- weekly entry ----------
    def enter(self):
        side, size = self.signal()
        if side == "FLAT":
            self.counts["FLAT"] += 1
            return
        chain = self.current_slice.option_chains.get(self.canon)
        S = self.securities[self.spy].price
        if chain is None or S <= 0:
            self.counts["NO_CHAIN"] += 1
            return
        target = self.time.date() + timedelta(days=28)
        exps = sorted({c.expiry.date() for c in chain}, key=lambda d: (abs((d - target).days), d))
        for ex in exps[:2]:                              # 28 days out, or the nearest listed alternative
            legs = {}
            for c in chain:
                if c.expiry.date() == ex and c.bid_price > 0 and c.ask_price > 0:
                    legs.setdefault(c.strike, {})["C" if c.right == OptionRight.CALL else "P"] = c
            both = [k for k, v in legs.items() if len(v) == 2]
            if both:
                K = min(both, key=lambda k: abs(k - S))
                n = max(1, round(size * NOTIONAL / (100 * S)))
                q = -n if side == "SELL" else n
                self.market_order(legs[K]["C"].symbol, q, tag=f"{side} x{size:.2f}")
                self.market_order(legs[K]["P"].symbol, q, tag=f"{side} x{size:.2f}")
                self.counts[side] += 1
                self.hedge()
                return
        self.counts["NO_CHAIN"] += 1

    # ---------- daily delta hedge ----------
    def hedge(self):
        S = self.securities[self.spy].price
        if S <= 0:
            return
        d = 0.0
        for sym in list(self.portfolio.keys()):
            h = self.portfolio[sym]
            if h.quantity == 0 or sym.security_type != SecurityType.OPTION:
                continue
            sec = self.securities[sym]
            T = max((sym.id.date.date() - self.time.date()).days + 0.25, 0) / 365.0
            if sym.id.date.date() < self.time.date():
                continue
            bid, ask = sec.bid_price, sec.ask_price
            mid = (bid + ask) / 2 if bid > 0 and ask > 0 else sec.price
            cp = "C" if sym.id.option_right == OptionRight.CALL else "P"
            d += h.quantity * 100 * delta(S, sym.id.strike_price, T if sym.id.date.date() > self.time.date() else 0, mid, cp)
        target = -round(d)
        cur = self.portfolio[self.spy].quantity
        if abs(target - cur) >= 1:
            self.market_order(self.spy, target - cur, tag="hedge")

    def on_end_of_algorithm(self):
        self.log(f"entries: {self.counts}")
