"""python -m edge_lab --replay DIR [--validate] [--harmonics] [--output DIR]

Stage 1 (default): strategy x horizon versus same-ticker random entry, in sample.
Stage 2 (--validate): the same table on a sealed final period, on reserved tickers
and per calendar year. Writes edge.json/edge.md or validation.json/validation.md.
"""
import argparse
import json
from pathlib import Path

from . import splits
from .events import load_bars, load_events
from .ledger import record
from .report import build, markdown

DEFAULT_LEDGER = Path.home() / '.pulsedesk' / 'edge_holdout_ledger.jsonl'


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--replay', required=True, type=Path)
    p.add_argument('--output', type=Path, help='defaults to <replay>/edge')
    p.add_argument('--horizons', type=int, nargs='+', default=[2, 10, 20])
    p.add_argument('--cost-bps', type=float, default=10)
    p.add_argument('--sims', type=int, default=2000)
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--keep-overlaps', action='store_true')
    p.add_argument('--harmonics', action='store_true', help='add Harmonics buy candidates')
    p.add_argument('--validate', action='store_true', help='stage 2 out-of-sample checks')
    p.add_argument('--holdout-start', help='first session of the sealed period (default: last 40%%)')
    p.add_argument('--reserved', help='comma-separated reserved tickers (default: fixed hash half)')
    p.add_argument('--ledger', type=Path, default=DEFAULT_LEDGER)
    a = p.parse_args(argv)

    manifest = json.loads((a.replay / 'manifest.json').read_text())
    start, end = manifest['start'], manifest['asof']
    events = load_events(a.replay)
    tickers = [c['ticker'] for c in manifest.get('coverage', []) if c.get('status') == 'ok'] \
        or sorted({e.ticker for e in events})
    bars = load_bars(a.replay / 'prices', tickers)
    rule_hash = manifest.get('rule_hash')
    if a.harmonics:
        from .harmonics_adapter import harmonic_events
        events += harmonic_events(bars, start, end)
        rule_hash = f'{rule_hash}+harmonics'
    common = dict(horizons=a.horizons, cost_bps=a.cost_bps, sims=a.sims, seed=a.seed,
                  dedupe=not a.keep_overlaps)
    out = a.output or a.replay / 'edge'
    out.mkdir(parents=True, exist_ok=True)

    if a.validate:
        reserved = a.reserved.split(',') if a.reserved else None
        result = splits.validate(events, bars, start, end, a.holdout_start, reserved, **common)
        result['ledger_warning'] = record(a.ledger, result['holdout_start'], end, rule_hash,
                                          result['reserved_tickers'])
        name, text = 'validation', splits.markdown(result)
    else:
        result = build(events, bars, start, end, **common)
        name, text = 'edge', markdown(result)
    result['replay'] = dict(rule_hash=rule_hash, universe=manifest.get('universe'),
                            limitations=manifest.get('limitations'))
    (out / f'{name}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (out / f'{name}.md').write_text(text)
    print(text)


if __name__ == '__main__':
    main()
