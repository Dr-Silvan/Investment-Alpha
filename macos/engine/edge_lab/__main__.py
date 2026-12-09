"""python -m edge_lab --replay DIR [--output DIR]

Reads a historical_replay output directory and writes edge.json and edge.md.
"""
import argparse
import json
from pathlib import Path

from .events import load_bars, load_events
from .report import build, markdown


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--replay', required=True, type=Path)
    p.add_argument('--output', type=Path, help='defaults to <replay>/edge')
    p.add_argument('--horizons', type=int, nargs='+', default=[2, 10, 20])
    p.add_argument('--cost-bps', type=float, default=10)
    p.add_argument('--sims', type=int, default=2000)
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--keep-overlaps', action='store_true')
    a = p.parse_args(argv)
    manifest = json.loads((a.replay / 'manifest.json').read_text())
    events = load_events(a.replay)
    bars = load_bars(a.replay / 'prices', {e.ticker for e in events})
    result = build(events, bars, manifest['start'], manifest['asof'], a.horizons,
                   a.cost_bps, a.sims, a.seed, dedupe=not a.keep_overlaps)
    result['replay'] = dict(rule_hash=manifest.get('rule_hash'), universe=manifest.get('universe'),
                            limitations=manifest.get('limitations'))
    out = a.output or a.replay / 'edge'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'edge.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (out / 'edge.md').write_text(markdown(result))
    print(markdown(result))


if __name__ == '__main__':
    main()
