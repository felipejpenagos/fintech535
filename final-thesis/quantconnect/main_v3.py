# region imports
from AlgorithmImports import *
from math import log, sqrt, exp, erf
# endregion

# "Sell the Premium, Skip the Herd" v3 on QuantConnect: the realistic version.
#   - three sleeves: SPY, QQQ, IWM (equal notional; our research found the split rule barely matters)
#   - a new 1-month ATM straddle every Friday per sleeve (expiry = listed date 25-31 days out, nearest 28)
#     (daily entries did slightly better in our simulation, but exceed the free plan's 10,000-order limit)
#   - VIX closed yesterday at a 21-day high              -> BUY the straddle, size 1
#   - else the ETF closed yesterday above its 200-day avg  -> SELL the straddle, size = clip((1y median VIX / VIX)^2, 0.25, 2)
#   - else flat. Each sleeve delta-hedged daily with its ETF, held to expiry.
#   - size: 6% of capital in notional per sleeve per weekly entry at size 1 (~0.7x capital open at size 1).
#     v2 at 10%/week-equivalent hit QuantConnect's margin limits, because its stock hedges also need margin.
#   - hedge only when the hedge is off by more than 0.25% of capital, to keep the order count down
#   - run in two halves (parameters start_year / end_year): 2015-2020 and 2021-2026, each under 10,000 orders
#   - realistic frictions left ON: QuantConnect's commissions, its early-assignment simulation, its margin checks
#   - cash earns the 3-month T-bill (yearly average, FRED DGS3MO), credited daily
# Not replicated (no QuantConnect data): the COR1M implied-correlation switch and sizing.

R = 0.04                                                   # only used inside the hedge-delta formula
QY = {"SPY": 0.013, "QQQ": 0.006, "IWM": 0.013}
NOTIONAL_FRAC = 0.06
HEDGE_BAND = 0.0025
TBILL = {2015: 0.05, 2016: 0.32, 2017: 0.95, 2018: 1.97, 2019: 2.10, 2020: 0.36, 2021: 0.05,
         2022: 2.10, 2023: 5.28, 2024: 5.18, 2025: 4.20, 2026: 3.89}   # % per year


def ncdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def bs(S, K, T, v, cp, q):
    if T <= 0 or v <= 0:
        return max(S - K, 0) if cp == "C" else max(K - S, 0)
    d1 = (log(S / K) + (R - q + v * v / 2) * T) / (v * sqrt(T)); d2 = d1 - v * sqrt(T)
    if cp == "C":
        return S * exp(-q * T) * ncdf(d1) - K * exp(-R * T) * ncdf(d2)
    return K * exp(-R * T) * ncdf(-d2) - S * exp(-q * T) * ncdf(-d1)


def delta(S, K, T, price, cp, q):
    if T <= 1e-6:
        return (1.0 if S > K else 0.0) if cp == "C" else (-1.0 if S < K else 0.0)
    lo, hi = 0.01, 3.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, cp, q) < price else (lo, mid)
    v = (lo + hi) / 2
    d1 = (log(S / K) + (R - q + v * v / 2) * T) / (v * sqrt(T))
    return exp(-q * T) * (ncdf(d1) if cp == "C" else ncdf(d1) - 1)


class SellThePremiumV3(QCAlgorithm):

    def initialize(self):
        y0 = int(self.get_parameter("start_year", 2015)); y1 = int(self.get_parameter("end_year", 2020))
        self.set_start_date(y0, 1, 1)
        self.set_end_date(y1, 12, 31) if y1 < 2026 else self.set_end_date(2026, 11, 30)
        self.set_cash(25_000_000)
        self.set_risk_free_interest_rate_model(ConstantRiskFreeRateInterestRateModel(0))   # Sharpe on total return (incl. T-bill)
        self.settings.minimum_order_margin_portfolio_percentage = 0

        self.sleeves = {}
        for t in ["SPY", "QQQ", "IWM"]:
            eq = self.add_equity(t, Resolution.HOUR, data_normalization_mode=DataNormalizationMode.RAW)
            opt = self.add_option(t, Resolution.HOUR)
            opt.set_filter(lambda u: u.include_weeklys().strikes(-3, 3).expiration(20, 35))
            self.sleeves[t] = dict(eq=eq.symbol, canon=opt.symbol)
        self.vix = self.add_index("VIX", Resolution.DAILY).symbol

        self.counts = {t: {"SELL": 0, "BUY": 0, "FLAT": 0, "NO_CHAIN": 0, "REJECTED": 0} for t in self.sleeves}
        self.interest = 0.0
        spy = self.sleeves["SPY"]["eq"]
        self.schedule.on(self.date_rules.every(DayOfWeek.FRIDAY), self.time_rules.before_market_close(spy, 20), self.enter_all)
        self.schedule.on(self.date_rules.every_day(spy), self.time_rules.before_market_close(spy, 10), self.hedge_all)
        self.schedule.on(self.date_rules.every_day(spy), self.time_rules.after_market_open(spy, 1), self.accrue)

    # ---------- T-bill interest on positive cash ----------
    def accrue(self):
        cash = self.portfolio.cash_book["USD"].amount
        if cash > 0:
            amt = cash * TBILL.get(self.time.year, 4.0) / 100 / 252
            self.portfolio.cash_book["USD"].add_amount(amt)
            self.interest += amt

    # ---------- signals: closes before today ----------
    def closes(self, sym, n, adjusted=False):
        kw = dict(data_normalization_mode=DataNormalizationMode.ADJUSTED) if adjusted else {}
        h = self.history(sym, n, Resolution.DAILY, **kw)
        if h.empty:
            return None
        c = h["close"].droplevel(0) if isinstance(h.index, pd.MultiIndex) else h["close"]
        return c if len(c) >= n * 0.95 else None

    def signals(self):
        vix = self.closes(self.vix, 260)
        if vix is None:
            return None, None
        spike = vix.iloc[-1] >= vix.iloc[-21:].max() - 1e-9
        size = min(max((vix.iloc[-252:].median() / vix.iloc[-1]) ** 2, 0.25), 2.0)
        return spike, size

    # ---------- daily entries ----------
    def enter_all(self):
        spike, size = self.signals()
        if spike is None or self.transactions.orders_count > 9_700:      # leave room for hedges/expiries under the cap
            return
        for t, s in self.sleeves.items():
            if spike:
                self.enter(t, s, "BUY", 1.0)
                continue
            px = self.closes(s["eq"], 200, adjusted=True)
            if px is not None and px.iloc[-1] > px.mean():
                self.enter(t, s, "SELL", size)
            else:
                self.counts[t]["FLAT"] += 1

    def enter(self, t, s, side, size):
        chain = self.current_slice.option_chains.get(s["canon"])
        S = self.securities[s["eq"]].price
        if chain is None or S <= 0:
            self.counts[t]["NO_CHAIN"] += 1
            return
        target = self.time.date() + timedelta(days=28)
        exps = sorted({c.expiry.date() for c in chain if 25 <= (c.expiry.date() - self.time.date()).days <= 31},
                      key=lambda d: (abs((d - target).days), d))
        for ex in exps[:2]:
            legs = {}
            for c in chain:
                if c.expiry.date() == ex and c.bid_price > 0 and c.ask_price > 0:
                    legs.setdefault(c.strike, {})["C" if c.right == OptionRight.CALL else "P"] = c
            both = [k for k, v in legs.items() if len(v) == 2]
            if not both:
                continue
            K = min(both, key=lambda k: abs(k - S))
            n = int(round(size * NOTIONAL_FRAC * self.portfolio.total_portfolio_value / (100 * S)))
            if n < 1:
                return
            strat = OptionStrategies.straddle(s["canon"], K, legs[K]["C"].expiry)
            tickets = self.sell(strat, n, tag=f"{t} SELL x{size:.2f}") if side == "SELL" else self.buy(strat, n, tag=f"{t} BUY")
            if any(tk.status == OrderStatus.INVALID for tk in tickets):
                self.counts[t]["REJECTED"] += 1                  # QuantConnect's margin check said no
            else:
                self.counts[t][side] += 1
            return
        self.counts[t]["NO_CHAIN"] += 1

    # ---------- daily delta hedge per sleeve ----------
    def hedge_all(self):
        today = self.time.date()
        for t, s in self.sleeves.items():
            S = self.securities[s["eq"]].price
            if S <= 0:
                continue
            d = 0.0
            for sym in list(self.portfolio.keys()):
                h = self.portfolio[sym]
                if h.quantity == 0 or sym.security_type != SecurityType.OPTION or sym.underlying != s["eq"]:
                    continue
                exd = sym.id.date.date()
                if exd < today:
                    continue
                sec = self.securities[sym]
                mid = (sec.bid_price + sec.ask_price) / 2 if sec.bid_price > 0 and sec.ask_price > 0 else sec.price
                cp = "C" if sym.id.option_right == OptionRight.CALL else "P"
                T = 0 if exd == today else ((exd - today).days + 0.25) / 365.0
                d += h.quantity * 100 * delta(S, sym.id.strike_price, T, mid, cp, QY[t])
            diff = -round(d) - self.portfolio[s["eq"]].quantity
            if abs(diff) * S > HEDGE_BAND * self.portfolio.total_portfolio_value or (abs(diff) >= 1 and d == 0):
                self.market_order(s["eq"], diff, tag=f"{t} hedge")

    def on_end_of_algorithm(self):
        self.log(f"entries: {self.counts}")
        self.log(f"T-bill interest credited: {self.interest:,.0f}")
        self.log(f"orders used: {self.transactions.orders_count}")
