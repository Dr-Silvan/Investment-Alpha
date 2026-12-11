"""Stage summary for a list of detected signals (one row per signal) for the app's 요약표.

argv: runtime path. stdin: JSON list of {id, ticker, session}. Read-only research display.
"""
import json, re, sys
from pathlib import Path
runtime = Path(sys.argv[1])
sys.path.insert(0, str(runtime)); sys.path.insert(0, str(Path(__file__).parent / 'DecisionSupport'))
HOLD_DAYS = 60  # stage-v3 cap


def priority(stage):
    """List group, lower first: entry next (3·4) → watching (1·2) → holding (5) → waiting (no episode) → ended."""
    if stage['lifecycle'] != 'Active':
        return 3 if stage.get('state') == 'wait' else 4
    return 0 if stage['stage'] in (3, 4) else 1 if stage['stage'] in (1, 2) else 2


def pick(stage):
    """Which strategy document stands for the ticker: active ones by urgency, then an ended episode over none."""
    return (priority(stage) if stage['lifecycle'] == 'Active' else 3 if stage.get('state') == 'ended' else 4,
            -stage['stage'], -stage['peak_stage'])


def horizon(n):
    """Stage 5 = the managed trade, 2-4 = the plan traded from that stage (stage-v3 exits), else 20 sessions."""
    return 'rule' if n == 5 else 'plan' if n in (2, 3, 4) else '20'


FAMILY = {'momentum': '모멘텀', 'money_flow': '자금 흐름', 'trend': '추세', 'pattern': '패턴', 'divergence': '다이버전스'}


def main():
    from edge_lab.live import stage_view, app_document, STRATEGY_OF
    events = json.load(sys.stdin)
    universe = {}
    path = Path(__file__).parent / 'stage_v2_sp500.json'
    if path.exists():
        universe = json.loads(path.read_text()).get('stats', {})
    spy = runtime / 'data/watchlist/history/SPY.json'
    cache, rows = {}, []
    for e in events:
        ticker, session = e['ticker'], e['session']
        if not re.fullmatch(r'[A-Z0-9.^=-]{1,20}', ticker):
            continue
        key = (ticker, session)
        try:
            if key not in cache:
                saved = json.loads((runtime / 'data/watchlist/history' / f'{ticker}.json').read_text())
                bars = [b for b in saved['bars'] if b['date'] <= session]
                view = stage_view(bars, spy if spy.exists() else None, with_stats=True)
                docs = []
                for sid in STRATEGY_OF:
                    stage, plan = app_document(view, sid, bars[-1]['close'])
                    docs.append((stage, plan))
                cache[key] = (view, docs, bars[-1]['close'])
            view, docs, close = cache[key]
            stage, plan = min(docs, key=lambda d: pick(d[0]))
            name = stage['strategy']
            live = next((r for r in view.get('items', []) if r['strategy'] == name and r['outcome'] == 'holding'), None)
            holding = dict(held=live['days_held'], hold_days=HOLD_DAYS, unrealized=live.get('unrealized'),
                           stop=live.get('stop')) if live and stage['stage'] == 5 else None
            cell = universe.get(name, {}).get(str(stage['stage']), {}).get(horizon(stage['stage']), {})
            expected = risk = None
            if plan['status'] == 'valid' and plan['entry']:
                expected = plan['target'] / plan['entry'] - 1
                risk = plan['stop'] / plan['entry'] - 1
            # Price already above the plan's max entry (and not a held position): the plan is a
            # pullback limit, so also report the R:R if bought at today's close.
            wait = None
            if (plan['status'] == 'valid' and plan.get('max_entry') and plan.get('note') != '보유 중 진입가'
                    and close > plan['max_entry']):
                wait = dict(close=close, max_entry=plan['max_entry'], limit=plan['entry'],
                            gap=max(0.0, 1 - plan['entry'] / close),
                            now_rr=(plan['target'] - close) / (close - plan['stop']) if close > plan['stop'] else None)
            own = ((view.get('stats') or {}).get('stats') or {}).get(name or '', {}).get(str(stage['stage']), {}) \
                .get(horizon(stage['stage']), {})
            rows.append(dict(id=e['id'], ticker=ticker, session=session, strategy=name, stage=stage['stage'],
                             peak=stage['peak_stage'], badge=stage['badge'], active=stage['lifecycle'] == 'Active',
                             expected=expected, risk=risk, rr=plan.get('rr'), own_win=own.get('win'), own_mean=own.get('mean'), own_n=own.get('n', 0), win=cell.get('win'), mean=cell.get('mean'), n=cell.get('n', 0),
                             score=view.get('score', 0), families=[FAMILY.get(f, f) for f in view.get('families', [])],
                             grade=view.get('grade'), priority=priority(stage), holding=holding,
                             entry_window=stage.get('entry_window'), end_reason=stage.get('end_reason'), wait=wait))
        except Exception as err:
            rows.append(dict(id=e['id'], ticker=ticker, session=session, error=f'{type(err).__name__}: {err}'))
    print(json.dumps(dict(ok=True, rows=rows), ensure_ascii=False, allow_nan=False))


try:
    main()
except Exception as err:
    print(json.dumps(dict(ok=False, error=str(err), rows=[]), ensure_ascii=False))
