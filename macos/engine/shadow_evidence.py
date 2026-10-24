"""Read-only source replay into a separate output directory. Never sends messages."""
import argparse, importlib.util, json, shutil
from pathlib import Path
from scan_watchlist import scan_one
from notify_signals import messages, load_watchlist
from evidence_store import enrich
from market_context import collect


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--baseline',type=Path,required=True);args=parser.parse_args()
    source=args.source.resolve();out=args.output.resolve()
    if source==out or source in out.parents:raise ValueError('Shadow output must be outside source engine')
    out.mkdir(parents=True,exist_ok=True);history=out/'data/watchlist/history';history.mkdir(parents=True,exist_ok=True)
    spec=importlib.util.spec_from_file_location('baseline_scan',args.baseline);baseline=importlib.util.module_from_spec(spec);spec.loader.exec_module(baseline)
    symbols=load_watchlist(source/'종목목록.txt')['tickers'];rows=[]
    for symbol in symbols:
        shutil.copy2(source/f'data/watchlist/history/{symbol}.json',history/f'{symbol}.json')
        before=baseline.scan_one(symbol,history.parent,False);after=scan_one(symbol,history.parent,False)
        assert before=={k:v for k,v in after.items() if k!='supplemental'},symbol+' primary signal changed'
        rows.append(after)
    session=max(r['date'] for r in rows)
    report=dict(results=rows,errors={},market=collect(session,out/'data/supplemental/market',False))
    original=messages(report,session,discount_enabled=True)
    augmented=enrich(report,original,out,True)
    assert [k for k,t in original]==[k for k,t in augmented]
    assert augmented==enrich(report,original,out,True),'Replay changed frozen text'
    report['shadow']={'stocks':len(symbols),'signal_keys_unchanged':True,'events':len(original),'sent':0}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    (out/'preview.txt').write_text('\n\n---\n\n'.join(text for key,text in augmented))
    print(json.dumps(report['shadow'],ensure_ascii=False))

if __name__=='__main__':main()
