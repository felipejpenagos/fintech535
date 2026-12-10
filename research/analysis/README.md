# Research: the thesis on real option quotes

Code only. The data (LSEG option quotes, ATM implied vol, VIX term structure, implied correlation, plus FRED) is pulled by
`.github/workflows/research_fetch.yml` / `research_fred.yml`, encrypted in the runner, and decrypted only on the analyst's
machine (`RESEARCH_DATA=...`). Raw LSEG data is never committed or published; the page shows derived results only
(`final-thesis/research.json`).

| file | what |
|---|---|
| `load.py` | daily panel: VIX, VIX3M, VIX9D, VVIX, COR1M/3M, SPX, SPY, SPX/SPY 30-day ATM implied vol, FRED |
| `engine.py` | delta-hedged short options on real SPY quotes: weekly entries 2015-2026, sold at bid or mid, hedged daily, settled at intrinsic |
| `structs.py` | straddle, strangle, single legs, spreads, condor, put-write built from the legs |
| `synth.py` | the same hedge simulated on SPX with LSEG's daily ATM vol (2006-2026); correlation 0.95 with real-quote P&L |
| `signals.py` | signals known the day before entry: macro correlation switch, HAR-RV forecast, term structure, VVIX, implied correlation, VIX spike |
| `protocol.py` | design on 2006-2014 (simulated), test once on 2015-2026 real quotes; walk-forward ML challengers |
| `build_results.py` | everything on the page's Research tab |
| `sizing.py` | splitting across SPY/QQQ/IWM and book-level sizing (vol target, drawdown halving), walk-forward |
| `daily_vs_weekly.py` | same notional entered daily vs Fridays only (simulation 2006-2026) |
| `leverage.py`, `sizecap.py` | Reg-T margin model: how large the book can be, margin-aware trimming, size caps |
| `structs_margin.py` | which short structure earns most per dollar of margin (straddle, strangles, puts) |
