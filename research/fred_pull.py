"""Save the tracker's FRED panel plus extra public series for research (encrypted with the LSEG data)."""
import sys, os
sys.path.insert(0, "final-thesis/src")
import tracker as T
import pandas as pd
os.makedirs("research/data", exist_ok=True)
T.START = "1997-01-01"
extra = ["VXVCLS", "DGS3MO", "T10Y2Y", "NFCI", "STLFSI4", "BAMLH0A0HYM2EY"]
cols = {}
for sid in T.SERIES + extra:
    try:
        cols[sid] = T.fetch(sid)
    except Exception as e:
        print(sid, "failed", type(e).__name__)
pd.DataFrame(cols).to_csv("research/data/fred.csv")
print("fred saved", {k: int(v.notna().sum()) for k, v in cols.items()})
