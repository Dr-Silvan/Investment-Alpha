"""Per-strategy operating rules (stage-v3 toggles), chosen on the app's III · 전략 연구 page.

The page shows the same toggles over past trades (edge_lab.trade_book); '이 전략에 적용' saves the
combination here and the live Stage view (edge_lab.live, tracker, alerts) uses it for signals on or
after the day it was applied. An episode that started earlier keeps the rule it started with.

File: <engine>/data/strategy_rules.json = {"history": [{"strategy", "from", "config", "at"}]}.
The newest entry per strategy whose 'from' is on or before a signal's session applies; none = DEFAULTS.

CLI (used by the app):
  python -m edge_lab.operating show
  python -m edge_lab.operating set STRATEGY '<json config>'
  python -m edge_lab.operating reset STRATEGY
"""
import json
import sys
from datetime import date, datetime
from pathlib import Path

from . import plans

STRATEGIES = ('Discount 50', 'Discount 200', 'Discount 50 터치', 'Discount 200 터치', 'Swing AVWAP')
CHOICES = dict(
    grade=('all', 'AB', 'A'),               # Stage 0: market/ticker grade on the signal day
    rsi=('all', '<30', '30-40', '40+'),     # Stage 1: signal-day RSI(14)
    plan=('zone', 'structure'),             # Stage 2: stop at a support zone (stop_window) / at the structure (2026-12-11)
    stop_window=(True, False),              # Stage 2: stop 0.5-2 ATR below the reference close (plan 'zone')
    rr2=(False, True),                      # Stage 2: R:R 2 or more only
    strong_target=(False, True),            # Stage 2: T1 zone with 3+ sources only
    reaction_volume=(False, True),          # Stage 3: reaction-bar volume under 1.5x the 20-day average
    volatility=(False, True),               # Stage 3: ATR at least 3% of the price
    entry=('limit1', 'open', 'limit3'),     # Stage 4
    exit=('A', 'B', 'C', 'H'),              # Stage 5: T1 all / hold past T1 / half and half / half T1 + half T2, stop to entry
    stop=(True, False),                     # Stage 5: close stop on (False: T1 or 60 sessions only)
)
BASE = dict(grade='all', rsi='all', plan='zone', stop_window=True, rr2=False, strong_target=False,
            reaction_volume=False, volatility=False, entry='limit1', exit='A', stop=True)
DEFAULTS = {
    'Discount 50': dict(BASE, reaction_volume=True),
    # 2026-12-11 (user): structural stop + half/half exit for Discount 200 and Swing AVWAP (edge_lab.plan_study).
    'Discount 200': dict(BASE, reaction_volume=True, plan='structure', exit='H'),
    'Discount 50 터치': dict(BASE),
    'Discount 200 터치': dict(BASE),
    'Swing AVWAP': dict(BASE, volatility=True, plan='structure', exit='H'),
}


def rules_path():
    """The operating engine's file: $PULSEDESK_RULES, else the Mac runtime engine's data folder when it
    exists (the app bundle carries its own copy of this package), else this checkout's engine/data."""
    import os
    if os.environ.get('PULSEDESK_RULES'):
        return Path(os.environ['PULSEDESK_RULES'])
    mac = Path.home() / 'Library/Application Support/PulseDesk/engine'
    if mac.is_dir():
        return mac / 'data' / 'strategy_rules.json'
    return Path(__file__).resolve().parent.parent / 'data' / 'strategy_rules.json'


def default(strategy):
    return dict(DEFAULTS.get(strategy, BASE))


def clean(config, strategy=None):
    """A full, valid config: unknown keys dropped, bad values replaced by the default."""
    out = default(strategy)
    for k, v in (config or {}).items():
        if k in CHOICES and v in CHOICES[k]:
            out[k] = v
    return out


def load(path=None):
    try:
        data = json.loads(Path(path or rules_path()).read_text())
        return data if isinstance(data.get('history'), list) else {'history': []}
    except (OSError, ValueError, AttributeError):
        return {'history': []}


def config_at(strategy, session=None, path=None, book=None):
    """Config for a signal on `session` (ISO date); None = the latest."""
    rows = [h for h in (book or load(path))['history'] if h.get('strategy') == strategy
            and (session is None or h.get('from', '') <= session)]
    return clean(rows[-1]['config'], strategy) if rows else default(strategy)


def save(strategy, config, path=None, today=None):
    if strategy not in STRATEGIES:
        raise ValueError(f'unknown strategy {strategy}')
    p = Path(path or rules_path())
    book = load(p)
    book['history'].append(dict(strategy=strategy, config=clean(config, strategy),
                                **{'from': (today or date.today()).isoformat(),
                                   'at': datetime.now().isoformat(timespec='seconds')}))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(book, ensure_ascii=False, indent=1))
    tmp.replace(p)
    return book


def limits(config):
    """The plan-side settings of a config: (filters for planning.blocked, stop window, extra checks)."""
    f = {}
    if config['reaction_volume']:
        f['reaction_volume_max'] = 1.5
    if config['volatility']:
        f['atr_pct_min'] = 0.03
    window = (plans.STOP_MIN, plans.STOP_MAX) if config['stop_window'] else (0.0, 99.0)
    return f, window


def rsi_ok(config, rsi):
    r = config['rsi']
    if r == 'all':
        return True
    if rsi is None:
        return False
    return rsi < 30 if r == '<30' else 30 <= rsi < 40 if r == '30-40' else rsi >= 40


def grade_ok(config, grade):
    g = config['grade']
    return g == 'all' or (grade in ('A', 'B') if g == 'AB' else grade == 'A')


def plan_ok(config, plan):
    """None, or the reason the plan fails the Stage 2 toggles."""
    if config['rr2'] and plan['rr'] < 2.0:
        return 'rr_below_2'
    if config['strong_target'] and plan['t1_zone']['strength'] < 3:
        return 'weak_target'
    return None


def exit_plan(config, plan):
    """The plan the exit rules see: with the stop off, no close ever sells below it."""
    return plan if config['stop'] else dict(plan, stop=0.0)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else 'show'
    if cmd == 'set':
        save(a[1], json.loads(a[2]))
    elif cmd == 'reset':
        save(a[1], default(a[1]))
    elif cmd != 'show':
        raise SystemExit(f'unknown command {cmd}')
    book = load()
    print(json.dumps(dict(ok=True, defaults=DEFAULTS, current={s: config_at(s, book=book) for s in STRATEGIES},
                          history=book['history'][-50:]), ensure_ascii=False))


if __name__ == '__main__':
    main()
