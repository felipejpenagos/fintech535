<div align="center">

# FINTECH 535: Options Strategies on Real Quotes

### Five homeworks and a final project: backtests on LSEG option data, a bot that writes orders every night, and a volatility strategy tracked live

[![Final project](https://img.shields.io/badge/Live-Final%20project-2EA44F?style=flat-square)](https://felipejpenagos.github.io/fintech535/final-thesis/)
[![Duke](https://img.shields.io/badge/Duke-FINTECH%20535-00539B?style=flat-square)](#about)
[![Data](https://img.shields.io/badge/Data-LSEG%20Workspace-001EFF?style=flat-square)](#data-and-secrets)
[![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)](#run-it)

**Felipe Jaramillo Penagos** · Duke University · Fall 2026

</div>

---

## Final project: Regime-Filtered Variance Risk Premium

**Page:** https://felipejpenagos.github.io/fintech535/final-thesis/

Index options usually price in more volatility than the index delivers. The strategy sells that difference with delta-hedged one-month straddles on SPY, QQQ and IWM, and stays out when the conditions that hurt option sellers show up.

Each evening, for each ETF, using the previous day's data:

1. If the VIX closed at its highest level of the last 21 trading days, **buy** the at-the-money straddle at the ask.
2. Otherwise **sell** it at the bid, but only if the ETF is above its 200-day average and a cross-asset correlation index (rates, credit, dollar, oil) is at or below the 80th percentile of its past year.
3. Size a sale between 0.25x and 2x: smaller when implied vol is high, larger when implied correlation is high.
4. Delta-hedge at every close and hold to expiry.

| Test | Result |
|---|---|
| SPY rule, real LSEG quotes 2015–2026, sold at the bid | Sharpe 0.92, worst drawdown −2.2% of notional |
| SPY + QQQ + IWM together | Sharpe 1.0–1.1 |
| Same rule rebuilt on QuantConnect (its own data, fills, commissions) | Sharpe 0.88 |
| Live record | Started at the 8 Dec 2026 close, updated nightly |

The return per dollar of notional is small (about 1.5% a year at one straddle open); the page explains what leverage and margin do to that, and lists the tests that would show the thesis is wrong.

```
final-thesis/
├── index.html            the page (reads the three JSON files below)
├── tracker.json          switch and market charts, from FRED
├── quotes.json           live record and rolling three-year check, from LSEG
├── research.json         research tables and figures
├── src/tracker.py        builds tracker.json
├── src/live_quotes.py    prices the straddles, replays the hedge, builds quotes.json
├── src/test_*.py         checks run before every nightly update
└── quantconnect/         the QuantConnect (LEAN) versions and their reports
research/analysis/        the research code behind the findings (no data is committed)
```

## Homeworks

| | Project | What it does | Page |
|---|---|---|---|
| HW1 | **[Option Surface Lab](hw1-option-surface/)** | Builds RICs for expired UUUU options, pulls their history from LSEG, draws call and put price surfaces, and measures how far trade prints sit from the bid-ask midpoint. | [Open](https://felipejpenagos.github.io/fintech535/hw1-option-surface/) |
| HW2 | **[Covered-Call Book](hw2-covered-call/)** | Buys 100 shares each Monday and writes that Friday's call on AAPL and MPWR, with a full blotter, ledger, Reg T margin account and NAV. | [Open](https://felipejpenagos.github.io/fintech535/hw2-covered-call/) |
| HW3 | **[Poor Man's Covered Call](hw3-pmcc/)** | Weekly ~0.30-delta calls sold against a long-dated ~0.80-delta call on AAPL and MP, compared with a covered call and buy-and-hold. | [Open](https://felipejpenagos.github.io/fintech535/hw3-pmcc/) |
| HW4 | **[The Wheel](hw4-wheel/)** | Weekly cash-secured puts, then covered calls after assignment, on AAPL and MP, against buy-and-hold, the HW3 covered call and T-bills. | [Open](https://felipejpenagos.github.io/fintech535/hw4-wheel/) |
| HW5 | **[Final Cycle](hw5-final-cycle/)** | A wheel on Alphabet that sells options only when implied vol is above realized vol. `wheel_algo.py` runs every night and writes the next session's orders. | [Open](https://felipejpenagos.github.io/fintech535/hw5-final-cycle/) |

## What runs every night

Three GitHub Actions workflows, chained so that only one uses the LSEG account at a time:

| Workflow | What it does | Writes |
|---|---|---|
| `nightly_orders.yml` | Runs `wheel_algo.py`: reads the price history and positions the course system pushes to this repo, reads implied vol from LSEG, and writes the next session's order for the course order filler. | `mkt/open_orders.json` |
| `thesis_tracker.yml` | Rebuilds the correlation switch and market charts from FRED. | `final-thesis/tracker.json` |
| `thesis_quotes.yml` | Prices the day's straddles on LSEG quotes and updates the live record and the wrong-if tests. | `final-thesis/quotes.json` |

The final project is a paper record on real quotes; only the HW5 bot sends orders to the course system.

## Data and secrets

Option quotes come from LSEG. The credentials live only in this repository's GitHub secrets, raw quotes are never committed or published, and the pages show derived numbers only. Macro series come from FRED, which needs no key.

## Run it

```bash
git clone https://github.com/felipejpenagos/fintech535 && cd fintech535

# checks, no data access needed
python3 final-thesis/src/test_tracker.py && python3 final-thesis/src/test_live_quotes.py

python3 final-thesis/src/tracker.py        # FRED -> tracker.json
python3 final-thesis/src/live_quotes.py    # LSEG -> quotes.json (needs LSEG credentials)
```

Each homework folder has its own `src/` and, from HW2 on, a README with the details. The HW2 engine never imports LSEG, so its accounting is tested offline against hand-computed positions (58 engine checks, 34 RIC checks).

## About

Coursework for FINTECH 535, Advanced Design and Testing of Algorithmic Trading Systems, at Duke University.
