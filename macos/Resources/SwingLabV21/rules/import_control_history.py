"""One-time local import: never sends Telegram messages or alters trading rules."""
import contextlib,io,json
from pathlib import Path
from engine import Bar,calculate
from signals import evaluate as avwap
from discount_signals import evaluate as discount
from notify_signals import messages
import control_store as store

ROOT=Path(__file__).resolve().parent

def main():
    store.sync_watchlist()
    with store.connection() as db:
        if db.execute("SELECT 1 FROM settings WHERE key='history_import_v1'").fetchone():
            print('History already imported');return
        try:sent={r[0] for r in db.execute("SELECT event_key FROM deliveries WHERE status='sent'")}
        except Exception:sent=set()
    total=0;actual=0
    for symbol in store.active_tickers():
        p=ROOT/f'data/watchlist/history/{symbol}.json'
        if not p.exists():continue
        saved=json.loads(p.read_text());b=[Bar(**x) for x in saved['bars']]
        try:s=calculate(b);a=avwap(b,s);d=discount(b)
        except ValueError:continue
        for i,bar in enumerate(b):
            if bar.date<'2026-01-01':continue
            row=dict(ticker=symbol,date=bar.date,event=a[i]['event'],reason=a[i]['reason'],
                     low=bar.low,close=bar.close,vwap=s[i].vwap,discount=d[i],avwap_branch=a[i].get('branch'),
                     avwap_near_zone_reentry=a[i].get('near_zone_reentry',False),mechanical_suspicion=a[i].get('mechanical_suspicion',False),metadata=saved['metadata'])
            with contextlib.redirect_stdout(io.StringIO()):items=messages({'results':[row]},bar.date,calendar_checked=True,discount_enabled=True)
            for item in items:
                origin='imported_delivery' if item[0] in sent else 'reconstructed'
                store.record_signals({'results':[row]},[item],origin=origin)
                total+=1;actual+=int(origin=='imported_delivery')
    with store.connection() as db:db.execute("INSERT OR REPLACE INTO settings VALUES ('history_import_v1',?)",(store.utc(),))
    print('History imported:',total,'records;',actual,'previously delivered; all other records marked reconstructed')

if __name__=='__main__':main()
