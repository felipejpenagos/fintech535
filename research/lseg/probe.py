"""Probe the exact contracts the live job asks for. Metadata only."""
import datetime as dt, os, warnings
warnings.filterwarnings("ignore")
import lseg.data as ld
from lseg.data.content import historical_pricing as hp
s = ld.session.platform.Definition(app_key=os.environ["LSEG_APP_KEY"],
    grant=ld.session.platform.GrantPassword(username=os.environ["LSEG_USERNAME"], password=os.environ["LSEG_PASSWORD"]),
    signon_control=True).get_session(); s.open(); ld.session.set_default(s)
today = dt.date.today()
def n(ric, start, end, fields=("BID", "ASK")):
    try:
        df = hp.summaries.Definition(universe=ric, start=str(start), end=str(end), interval=hp.Intervals.DAILY, fields=list(fields)).get_data().data.df
        return f"{len(df)} rows, first {str(df.index.min())[:10]}" if df is not None else "none"
    except Exception as e:
        m = str(e); return "NOT FOUND" if "70005" in m else f"ERR {type(e).__name__} {m[:100]}"
D = dt.date
for ric, st in [("SPYL112675400.U", D(2026, 11, 13)), ("SPYL112675400.U", D(2026, 11, 28)), ("SPYL182669000.U", D(2026, 11, 20)), ("SPYL182669000.U", D(2026, 11, 28)),
                ("SPYL182669500.U", D(2026, 11, 20)), ("SPYL242672800.U", D(2026, 11, 27)), ("SPYL252672800.U", D(2026, 11, 27)),
                ("SPYL312672800.U", D(2026, 12, 4)), ("SPYA012772800.U", D(2026, 12, 4)), ("SPYL182669000.U", D(2026, 10, 1)),
                ("SPYL182670000.U", D(2026, 11, 20)), ("SPYL182672500.U", D(2026, 11, 20))]:
    print(f"{ric:18s} from {st}:", n(ric, st, today))
s.close()
